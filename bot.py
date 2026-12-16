import os
import re
import json
import asyncio
import time
from datetime import date
from decimal import Decimal

import django
from asgiref.sync import sync_to_async
from django.core.files.base import ContentFile
from django.utils import timezone
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

# Configura l'ambiente Django per l'uso standalone del bot.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'cash_manager.settings')
django.setup()

from reconciliation.models import (
    AcquisitionDraft,
    AcquisitionDraftImage,
    AppSetting,
    Company,
)
from reconciliation.draft_notifications import notify_new_acquisition_draft, send_unviewed_draft_reminders
from reconciliation.telegram_movimenti import (
    parse_movimento_entrata_message,
    save_movimento_from_telegram,
    message_local_date,
)
from reconciliation.telegram_fondo_cassa import (
    OPERATOR_HELP_TEXT,
    PRELEVA_DEST_PROMPT,
    is_fondo_saldo_query,
    parse_fondo_command,
    parse_preleva_destinazione,
    save_aggiungi_fondo_from_telegram,
    save_preleva_fondo_personale,
    save_preleva_fondo_to_cassa,
)
from reconciliation.telegram_spicci import (
    SPICCI_HINT,
    SPICCI_NEEDS_AMOUNT,
    parse_spicci_message,
)
from reconciliation.telegram_versamento import (
    VERSAMENTO_HINT,
    VERSAMENTO_NEEDS_AMOUNT,
    parse_versamento_message,
)
from reconciliation.ai_acquisition import (
    AI_ACQUISITION_MODE_FIVE,
    get_ai_acquisition_file_mode,
    is_valid_five_mode_file_count,
    is_valid_two_mode_file_count,
    max_acquisition_files_for_mode,
    min_acquisition_files_for_mode,
)
from reconciliation.views import _get_fondo_cassa, _get_saldo_cassa, _money

STEP_AWAITING_PHOTOS = 'awaiting_photos'
STEP_AWAITING_POS = 'awaiting_pos'
STEP_AWAITING_SCASSETTO = 'awaiting_scassettato'
STEP_VERSAMENTO_AMOUNT = 'awaiting_versamento_amount'
STEP_VERSAMENTO_DATE = 'awaiting_versamento_date'
STEP_SPICCI_AMOUNT = 'awaiting_spicci_amount'

# Attende la fine di un album / burst di foto prima di chiedere il POS (un solo messaggio).
PHOTO_BATCH_DEBOUNCE_SEC = 2.0

SALDO_QUERY_RE = re.compile(r'(?i)^saldo(?:\s+cassa)?\s*$')

DATE_TODAY_ALIASES = {
    '',
    'si',
    'sì',
    's',
    'ok',
    'oggi',
    'odierna',
    'yes',
    'y',
    'data odierna',
    'con data odierna',
    'usa oggi',
}


def _initial_session():
    return {
        'photos': [],
        'step': STEP_AWAITING_PHOTOS,
        'pag_pos_reale': None,
        'pos_prompt_sent': False,
        'pos_prompt_token': 0,
        'pos_prompt_task': None,
    }


def _acquisition_limits_sync(company):
    mode = get_ai_acquisition_file_mode(company)
    return {
        'mode': mode,
        'min': min_acquisition_files_for_mode(mode),
        'max': max_acquisition_files_for_mode(mode),
    }


def _is_valid_photo_count(mode, count):
    count = int(count or 0)
    if mode == AI_ACQUISITION_MODE_FIVE:
        return is_valid_five_mode_file_count(count)
    return is_valid_two_mode_file_count(count)


def _photo_docs_hint(mode):
    if mode == AI_ACQUISITION_MODE_FIVE:
        return (
            'riepilogo cassa (+ eventuale 2ª pagina), Contabile Lottomatica, '
            'Premi Gratta, Borderò Sisal; 6ª opzionale = Mooney'
        )
    return 'foglio cassa, Mooney, LIS, Contabile Lotto, Premi Gratta, Sisal'


def _pos_ask_message(mode, count, max_files):
    """Unico messaggio dopo il caricamento foto: chiede il totale POS."""
    docs = _photo_docs_hint(mode)
    lines = [
        f'Ricevute {count} foto (max {max_files}).',
        f'Documenti: {docs} (ordine libero).',
    ]
    if mode == AI_ACQUISITION_MODE_FIVE and count < 5:
        lines.append(f'Ne servono almeno 5 (ora {count}). Invia le foto mancanti.')
    else:
        lines.append('Inserisci totale POS reale (es. 1240,00).')
    lines.append('/annulla per ricominciare.')
    return '\n'.join(lines)


def _photo_guidance(mode, count, max_files):
    """Messaggio di contesto (es. se l'utente scrive testo prima del POS)."""
    return _pos_ask_message(mode, count, max_files)


def _photo_count_error(mode, count):
    if mode == AI_ACQUISITION_MODE_FIVE:
        return (
            f'Per questo protocollo servono 5 foto (standard) oppure 6 con Mooney '
            f'(ora ne hai {count}).\n'
            'Invia le foto mancanti, oppure /annulla.'
        )
    return (
        f'Numero foto non valido ({count}). Per Tabaccheria: da 1 a 7 foto '
        '(foglio + Mooney/LIS/Lotto/Gratta/Sisal).\n'
        '/annulla per ricominciare.'
    )


def _cancel_pos_prompt_task(session):
    task = (session or {}).get('pos_prompt_task')
    if task is not None and not task.done():
        task.cancel()
    if session is not None:
        session['pos_prompt_task'] = None


def _reset(context):
    session = context.user_data.get('draft_session')
    _cancel_pos_prompt_task(session)
    context.user_data['draft_session'] = _initial_session()
    context.user_data.pop('versamento_session', None)
    context.user_data.pop('spicci_session', None)
    context.user_data.pop('preleva_fondo_session', None)


def _preleva_fondo_session(context):
    return context.user_data.get('preleva_fondo_session')


def _start_preleva_fondo_session(context, importo):
    context.user_data['preleva_fondo_session'] = {'importo': importo}


def _versamento_session(context):
    return context.user_data.get('versamento_session')


def _spicci_session(context):
    return context.user_data.get('spicci_session')


def _start_spicci_awaiting_amount(context, descrizione='Spicci'):
    context.user_data['spicci_session'] = {
        'step': STEP_SPICCI_AMOUNT,
        'descrizione': descrizione,
    }


def _start_versamento_session(context, importo):
    context.user_data['versamento_session'] = {
        'step': STEP_VERSAMENTO_DATE,
        'importo_versato': importo,
    }


def _start_versamento_awaiting_amount(context):
    context.user_data['versamento_session'] = {
        'step': STEP_VERSAMENTO_AMOUNT,
        'importo_versato': None,
    }


def _parse_versamento_date(text):
    normalized = (text or '').strip().lower()
    if normalized in DATE_TODAY_ALIASES:
        return timezone.localdate()

    match = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?', normalized)
    if not match:
        raise ValueError('Data non valida')

    day = int(match.group(1))
    month = int(match.group(2))
    year_raw = match.group(3)
    if year_raw:
        year = int(year_raw)
        if year < 100:
            year += 2000
    else:
        year = timezone.localdate().year

    try:
        return date(year, month, day)
    except ValueError as exc:
        raise ValueError('Data non valida') from exc


def _parse_amount(text):
    cleaned = text.strip().replace('€', '').replace(' ', '')
    if not re.fullmatch(r'\d{1,9}([.,]\d{1,2})?', cleaned):
        raise ValueError('Importo non valido')
    if ',' in cleaned:
        return float(cleaned.replace('.', '').replace(',', '.'))
    return float(cleaned)


def _money_text(value):
    return f"€ {value:.2f}".replace('.', ',')


def _company_for_token(token):
    if token:
        setting = AppSetting.objects.filter(
            key='telegram_bot_token',
            value=token,
        ).select_related('company').first()
        if setting:
            return setting.company
    return Company.objects.order_by('id').first()


def _get_telegram_token():
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if token:
        return token
    setting = AppSetting.objects.filter(key='telegram_bot_token').exclude(value='').select_related('company').first()
    return setting.value.strip() if setting else ''


def _get_setting_sync(company, key, default=''):
    if not company:
        return default
    try:
        return AppSetting.objects.get(company=company, key=key).value
    except AppSetting.DoesNotExist:
        return default


def _get_reset_marker_sync(company):
    return _get_setting_sync(company, 'telegram_reset_sessions_at', '')


def _get_restart_marker_sync(company):
    return _get_setting_sync(company, 'telegram_bot_restart_requested_at', '')


def _remember_chat_sync(company, chat_id):
    if not company:
        return
    try:
        setting = AppSetting.objects.get(company=company, key='telegram_chat_ids')
        chat_ids = set(json.loads(setting.value))
    except (AppSetting.DoesNotExist, json.JSONDecodeError, TypeError):
        chat_ids = set()
        setting = None

    chat_ids.add(str(chat_id))
    value = json.dumps(sorted(chat_ids))
    if setting:
        setting.value = value
        setting.save(update_fields=['value'])
    else:
        AppSetting.objects.create(company=company, key='telegram_chat_ids', value=value)


async def _prepare_context(update: Update, context: ContextTypes.DEFAULT_TYPE):
    company = context.application.bot_data.get('company')
    chat_id = update.effective_chat.id if update.effective_chat else None
    if chat_id is not None and company:
        await sync_to_async(_remember_chat_sync)(company, chat_id)
        telegram_user = update.effective_user
        if telegram_user and telegram_user.username:
            from reconciliation.user_notifications import link_telegram_chat_to_user
            await sync_to_async(link_telegram_chat_to_user)(
                company, chat_id, telegram_user.username,
            )

    reset_marker = await sync_to_async(_get_reset_marker_sync)(company)
    seen_marker = context.user_data.get('telegram_reset_seen')
    current_session = context.user_data.get('draft_session')
    has_open_session = bool(current_session and current_session.get('photos'))
    if reset_marker and reset_marker != seen_marker:
        if seen_marker is None and not has_open_session:
            context.user_data['telegram_reset_seen'] = reset_marker
            context.user_data.setdefault('draft_session', _initial_session())
            return False
        context.user_data.clear()
        context.user_data['telegram_reset_seen'] = reset_marker
        context.user_data['draft_session'] = _initial_session()
        return True
    context.user_data.setdefault('draft_session', _initial_session())
    return False


def _save_draft_sync(company, operator, chat_id, photos, pag_pos_reale, totale_scassettato):
    if not company:
        raise RuntimeError('Nessuna azienda configurata per il bot Telegram.')
    draft = AcquisitionDraft.objects.create(
        company=company,
        source='telegram',
        operator=operator,
        telegram_chat_id=str(chat_id),
        pag_pos_reale=Decimal(str(pag_pos_reale)).quantize(Decimal('0.01')),
        totale_scassettato=Decimal(str(totale_scassettato)).quantize(Decimal('0.01')),
    )
    for index, photo_bytes in enumerate(photos, start=1):
        AcquisitionDraftImage.objects.create(
            draft=draft,
            image=ContentFile(photo_bytes, name=f'telegram_{chat_id}_{draft.id}_{index}.jpg'),
        )
    notify_new_acquisition_draft(draft, exclude_telegram_chat_id=str(chat_id))
    return draft.id


def _saldo_cassa_sync(company):
    if not company:
        raise RuntimeError('Nessuna azienda configurata per il bot Telegram.')
    return float(_get_saldo_cassa(company))


def _fondo_cassa_sync(company):
    if not company:
        raise RuntimeError('Nessuna azienda configurata per il bot Telegram.')
    return float(_get_fondo_cassa(company))


def _save_versamento_sync(company, operator, importo, versamento_date, note=''):
    from reconciliation.versamento_cassa import register_versamento
    return register_versamento(
        company,
        operator=operator or 'Telegram',
        importo_versato=importo,
        versamento_date=versamento_date,
        note=note or 'Registrato da Telegram',
        accantonamento=Decimal('0.00'),
        ricorda_promemoria=False,
    )


async def _try_register_spicci(update, context, text):
    try:
        parsed = parse_spicci_message(text)
    except ValueError as exc:
        await update.message.reply_text(f"{exc}\n\n{SPICCI_HINT}")
        return True

    if parsed is None:
        return False

    if parsed.get('needs_amount'):
        _start_spicci_awaiting_amount(context, parsed.get('descrizione') or 'Spicci')
        await update.message.reply_text(SPICCI_NEEDS_AMOUNT)
        return True

    if parsed.get('ambiguous'):
        await update.message.reply_text(SPICCI_HINT)
        return True

    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')
    movimento_date = await sync_to_async(message_local_date)(update)

    try:
        movimento, _, saldo_dopo = await sync_to_async(save_movimento_from_telegram)(
            company,
            operator,
            parsed,
            movimento_date,
        )
    except Exception as exc:
        await update.message.reply_text(f"Movimento non registrato: {exc}")
        return True

    await update.message.reply_text(
        "Uscita registrata in myTab.\n\n"
        f"Tipo: {movimento.get_tipo_display()}\n"
        f"Descrizione: {movimento.note}\n"
        f"Importo: -{_money_text(float(movimento.importo))}\n"
        f"Data: {movimento.date.strftime('%d/%m/%Y')}\n"
        f"Operatore: {movimento.operator}\n\n"
        "Contanti aggiornati. Lo trovi in Movimenti cassa."
    )
    await update.message.reply_text(f"Saldo cassa attuale: {_money_text(saldo_dopo)}")
    return True


async def _try_register_movimento_entrata(update, context, text):
    try:
        parsed = parse_movimento_entrata_message(text)
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return True

    if not parsed:
        return False

    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')
    movimento_date = await sync_to_async(message_local_date)(update)

    try:
        movimento, _, saldo_dopo = await sync_to_async(save_movimento_from_telegram)(
            company,
            operator,
            parsed,
            movimento_date,
        )
    except Exception as exc:
        await update.message.reply_text(f"Movimento non registrato: {exc}")
        return True

    segno = '+' if movimento.tipo == 'ENTRATA' else '-'
    await update.message.reply_text(
        "Movimento registrato in myTab.\n\n"
        f"Tipo: {movimento.get_tipo_display()}\n"
        f"Descrizione: {movimento.note}\n"
        f"Importo: {segno}{_money_text(float(movimento.importo))}\n"
        f"Data: {movimento.date.strftime('%d/%m/%Y')}\n"
        f"Operatore: {movimento.operator}\n\n"
        "Contanti aggiornati."
    )
    await update.message.reply_text(f"Saldo cassa attuale: {_money_text(saldo_dopo)}")
    return True


async def _try_register_fondo_command(update, context, text):
    try:
        parsed = parse_fondo_command(text)
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return True

    if not parsed:
        return False

    kind, importo = parsed
    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')
    movimento_date = await sync_to_async(message_local_date)(update)

    if kind == 'preleva':
        _start_preleva_fondo_session(context, importo)
        await update.message.reply_text(
            f'Prelievo da fondo: {_money_text(importo)}\n\n{PRELEVA_DEST_PROMPT}'
        )
        return True

    try:
        result = await sync_to_async(save_aggiungi_fondo_from_telegram)(
            company, operator, importo, movimento_date,
        )
        await update.message.reply_text(
            'Trasferimento registrato in myTab.\n\n'
            f'Importo: {_money_text(importo)}\n'
            f'Data: {movimento_date.strftime("%d/%m/%Y")}\n'
            f'Operatore: {operator}\n\n'
            'Contanti prelevati dalla cassa e versati sul fondo.'
        )
    except Exception as exc:
        await update.message.reply_text(f'Operazione non registrata: {exc}')
        return True

    await update.message.reply_text(
        f"Saldo contanti in cassa: {_money_text(result['saldo_cassa'])}\n"
        f"Saldo fondo cassa: {_money_text(result['fondo_cassa'])}"
    )
    return True


async def _complete_preleva_fondo(update, context, destinazione):
    session = _preleva_fondo_session(context)
    if not session:
        return False

    importo = session.get('importo')
    if importo is None:
        context.user_data.pop('preleva_fondo_session', None)
        await update.message.reply_text('Sessione prelievo non valida. Riprova con «preleva da fondo 50».')
        return True

    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')
    movimento_date = await sync_to_async(message_local_date)(update)

    try:
        if destinazione == 'personale':
            result = await sync_to_async(save_preleva_fondo_personale)(
                company, operator, importo, movimento_date,
            )
            await update.message.reply_text(
                'Prelievo personale registrato in myTab.\n\n'
                f'Importo: {_money_text(importo)}\n'
                f'Data: {movimento_date.strftime("%d/%m/%Y")}\n'
                f'Operatore: {operator}\n\n'
                'Decremento solo sul fondo cassa.'
            )
        else:
            result = await sync_to_async(save_preleva_fondo_to_cassa)(
                company, operator, importo, movimento_date,
            )
            await update.message.reply_text(
                'Trasferimento registrato in myTab.\n\n'
                f'Importo: {_money_text(importo)}\n'
                f'Data: {movimento_date.strftime("%d/%m/%Y")}\n'
                f'Operatore: {operator}\n\n'
                'Importo spostato dal fondo cassa ai contanti in cassa.'
            )
    except Exception as exc:
        await update.message.reply_text(f'Operazione non registrata: {exc}')
        context.user_data.pop('preleva_fondo_session', None)
        return True

    context.user_data.pop('preleva_fondo_session', None)
    await update.message.reply_text(
        f"Saldo contanti in cassa: {_money_text(result['saldo_cassa'])}\n"
        f"Saldo fondo cassa: {_money_text(result['fondo_cassa'])}"
    )
    return True


async def _watch_restart_requests(app):
    company = app.bot_data.get('company')
    initial_token = app.bot_data.get('telegram_token')
    initial_restart_marker = app.bot_data.get('restart_marker', '')

    while True:
        await asyncio.sleep(10)
        token = await sync_to_async(_get_telegram_token)()
        restart_marker = await sync_to_async(_get_restart_marker_sync)(company)
        if (token and token != initial_token) or (restart_marker and restart_marker != initial_restart_marker):
            print("Riavvio bot Telegram richiesto.")
            os._exit(0)


async def _watch_pending_draft_reminders(app):
    company = app.bot_data.get('company')
    while True:
        await asyncio.sleep(900)
        if company:
            await sync_to_async(send_unviewed_draft_reminders)(company)


async def _post_init(app):
    app.create_task(_watch_restart_requests(app))
    app.create_task(_watch_pending_draft_reminders(app))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _prepare_context(update, context)
    _reset(context)
    company = context.application.bot_data.get('company')
    limits = await sync_to_async(_acquisition_limits_sync)(company)
    if limits['mode'] == AI_ACQUISITION_MODE_FIVE:
        chiusura_hint = (
            f"foto chiusura (5 o 6, max {limits['max']}) → POS → scassettato"
        )
    else:
        chiusura_hint = (
            f"foto foglio + report (1–{limits['max']}, qualsiasi ordine) → POS → scassettato"
        )
    await update.message.reply_text(
        "Bot myTab pronto.\n\n"
        "Scrivi /aiuto per l'elenco completo dei comandi operatore.\n\n"
        "In sintesi:\n"
        f"• Chiusura cassa: {chiusura_hint}\n"
        "• Versati / Versamento importo — versamento in banca\n"
        "• Spicci / Monete importo — uscita spicci\n"
        "• Descrizione importo — entrata in cassa\n"
        "• aggiungi a fondo importo — cassa → fondo\n"
        "• preleva da fondo importo — poi personale o cassa\n"
        "• /saldo o «saldo cassa» — contanti in cassa\n"
        "• «saldo fondo» — totale fondo cassa"
    )


async def aiuto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _prepare_context(update, context)
    await update.message.reply_text(OPERATOR_HELP_TEXT)


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _prepare_context(update, context)
    _reset(context)
    await update.message.reply_text(
        "Operazione annullata. Invia le foto della chiusura "
        "(foglio e report in qualsiasi ordine), "
        "oppure scrivi «Versati 1234,50» (o «Versamento 1234,50») per un versamento."
    )


async def saldo_cassa(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _prepare_context(update, context)
    company = context.application.bot_data.get('company')
    try:
        saldo = await sync_to_async(_saldo_cassa_sync)(company)
        fondo = await sync_to_async(_fondo_cassa_sync)(company)
    except Exception as exc:
        await update.message.reply_text(f"Impossibile leggere i saldi: {exc}")
        return
    await update.message.reply_text(
        f"Saldo contanti in cassa: {_money_text(saldo)}\n"
        f"Saldo fondo cassa: {_money_text(fondo)}"
    )


async def _reject_photo_during_other_flow(update, context):
    if _preleva_fondo_session(context):
        await update.message.reply_text(
            "Stai completando un prelievo da fondo.\n\n"
            "Rispondi «personale» oppure «cassa», oppure usa /annulla."
        )
        return True
    if _spicci_session(context):
        await update.message.reply_text(
            "Stai registrando un'uscita spicci/monete.\n\n"
            "Scrivi l'importo (es. 50 o 25,50), oppure usa /annulla."
        )
        return True

    if _versamento_session(context):
        session = _versamento_session(context)
        if session.get('step') == STEP_VERSAMENTO_AMOUNT:
            await update.message.reply_text(
                "Stai registrando un versamento.\n\n"
                "Scrivi l'importo versato in banca (es. 2343,20), oppure usa /annulla."
            )
        else:
            await update.message.reply_text(
                "Stai registrando un versamento.\n\n"
                "Rispondi con la data (gg/mm) oppure «sì» per la data odierna, "
                "oppure usa /annulla."
            )
        return True
    return False


async def _flush_pos_prompt(context, chat_id, prompt_token):
    """Dopo il debounce: un solo messaggio con richiesta POS (fine album/burst)."""
    try:
        await asyncio.sleep(PHOTO_BATCH_DEBOUNCE_SEC)
    except asyncio.CancelledError:
        return

    session = context.user_data.get('draft_session')
    if not session or session.get('pos_prompt_token') != prompt_token:
        return
    if session.get('pos_prompt_sent'):
        return
    if session.get('step') == STEP_AWAITING_SCASSETTO:
        return

    photos = session.get('photos') or []
    if not photos:
        return

    company = context.application.bot_data.get('company')
    limits = await sync_to_async(_acquisition_limits_sync)(company)
    count = len(photos)
    session['pos_prompt_task'] = None

    # Protocollo 5/6: aspetta il minimo senza ripetere messaggi a ogni foto
    if limits['mode'] == AI_ACQUISITION_MODE_FIVE and count < 5:
        if not session.get('incomplete_prompt_sent'):
            session['incomplete_prompt_sent'] = True
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    f'Ricevute {count} foto. Ne servono 5 (o 6 con Mooney).\n'
                    'Continua a inviare le altre: ti chiederò il POS a fine caricamento.\n'
                    '/annulla per ricominciare.'
                ),
            )
        return

    session['pos_prompt_sent'] = True
    session['step'] = STEP_AWAITING_POS
    await context.bot.send_message(
        chat_id=chat_id,
        text=_pos_ask_message(limits['mode'], count, limits['max']),
    )


def _schedule_pos_prompt(context, chat_id):
    """Riavvia il timer: le foto di un album non generano messaggi intermedi."""
    session = context.user_data.setdefault('draft_session', _initial_session())
    if session.get('pos_prompt_sent') or session.get('step') == STEP_AWAITING_SCASSETTO:
        return
    _cancel_pos_prompt_task(session)
    token = int(session.get('pos_prompt_token') or 0) + 1
    session['pos_prompt_token'] = token
    session['pos_prompt_task'] = asyncio.create_task(
        _flush_pos_prompt(context, chat_id, token)
    )


async def _append_closure_photo(update, context, image_bytes):
    session = context.user_data.setdefault('draft_session', _initial_session())

    if session.get('step') == STEP_AWAITING_SCASSETTO:
        # Un solo avviso se qualcuno manda altre foto dopo il POS
        if not session.get('scassetto_photo_warned'):
            session['scassetto_photo_warned'] = True
            await update.message.reply_text(
                "Hai già inserito il totale POS.\n\n"
                "Inserisci l'importo scassettato oppure usa /annulla per ricominciare."
            )
        return

    company = context.application.bot_data.get('company')
    limits = await sync_to_async(_acquisition_limits_sync)(company)
    max_files = limits['max']
    count = len(session.get('photos') or [])

    if count >= max_files:
        # Silenzioso se il POS è già stato chiesto; altrimenti schedula un unico messaggio
        session['step'] = STEP_AWAITING_POS
        if not session.get('pos_prompt_sent'):
            _schedule_pos_prompt(context, update.effective_chat.id)
        return

    session['photos'].append(image_bytes)
    count = len(session['photos'])
    session['step'] = STEP_AWAITING_POS if count >= limits['min'] else STEP_AWAITING_PHOTOS

    # Nessuna risposta per foto: un solo messaggio POS a fine burst/album
    if not session.get('pos_prompt_sent'):
        _schedule_pos_prompt(context, update.effective_chat.id)


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _prepare_context(update, context)
    if await _reject_photo_during_other_flow(update, context):
        return

    photo_file = await update.message.photo[-1].get_file()
    image_bytes = bytes(await photo_file.download_as_bytearray())
    await _append_closure_photo(update, context, image_bytes)


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Accetta anche immagini inviate come file (non solo compressione foto Telegram)."""
    await _prepare_context(update, context)
    if await _reject_photo_during_other_flow(update, context):
        return

    doc = update.message.document
    mime = (doc.mime_type or '').lower() if doc else ''
    if not doc or not mime.startswith('image/'):
        await update.message.reply_text(
            "Per la chiusura cassa invia foto o file immagine (JPEG/PNG/HEIC)."
        )
        return

    file_obj = await doc.get_file()
    image_bytes = bytes(await file_obj.download_as_bytearray())
    await _append_closure_photo(update, context, image_bytes)


async def _ask_versamento_date(update, importo):
    await update.message.reply_text(
        f"Importo versamento: {_money_text(importo)}\n\n"
        "Vuoi che versi con data odierna?\n"
        "Oppure indica semplicemente la data preferita in formato gg/mm"
        " (es. 31/05 o 31/05/2026)."
    )


async def _try_start_versamento(update, context, text):
    try:
        parsed = parse_versamento_message(text)
    except ValueError as exc:
        await update.message.reply_text(f"{exc}\n\n{VERSAMENTO_HINT}")
        return True

    if parsed is None:
        return False

    if parsed.get('needs_amount'):
        _start_versamento_awaiting_amount(context)
        await update.message.reply_text(VERSAMENTO_NEEDS_AMOUNT)
        return True

    if parsed.get('ambiguous'):
        await update.message.reply_text(VERSAMENTO_HINT)
        return True

    importo = parsed.get('importo')
    if importo is None:
        return False

    _start_versamento_session(context, importo)
    await _ask_versamento_date(update, importo)
    return True


async def _complete_versamento(update, context, versamento_date):
    session = _versamento_session(context)
    if not session or session.get('step') != STEP_VERSAMENTO_DATE:
        return False

    importo = session.get('importo_versato')
    if importo is None:
        context.user_data.pop('versamento_session', None)
        await update.message.reply_text(f"Sessione versamento non valida.\n\n{VERSAMENTO_HINT}")
        return True

    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')

    try:
        versamento, _, saldo_dopo = await sync_to_async(_save_versamento_sync)(
            company,
            operator,
            importo,
            versamento_date,
            note='Registrato da Telegram',
        )
    except ValueError as exc:
        await update.message.reply_text(f"Versamento non registrato: {exc}")
        context.user_data.pop('versamento_session', None)
        return True
    except Exception as exc:
        await update.message.reply_text(f"Versamento non registrato: {exc}")
        context.user_data.pop('versamento_session', None)
        return True

    context.user_data.pop('versamento_session', None)
    await update.message.reply_text(
        "Versamento registrato in myTab.\n\n"
        f"Importo: {_money_text(float(versamento.importo_versato))}\n"
        f"Data: {versamento.date.strftime('%d/%m/%Y')}\n"
        f"Operatore: {versamento.operator}\n\n"
        "Uscita da cassa verso banca registrata.\n"
        "Lo trovi in Versamenti."
    )
    await update.message.reply_text(
        f"Saldo cassa attuale: {_money_text(saldo_dopo)}"
    )
    return True


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reset_applied = await _prepare_context(update, context)
    if reset_applied:
        await update.message.reply_text(
            "Sessione Telegram precedente azzerata da myTab.\n\n"
            "Invia una nuova foto della chiusura cassa oppure scrivi «Versati 1234,50» o «Versamento 1234,50»."
        )
        return

    text = (update.message.text or '').strip()

    if is_fondo_saldo_query(text):
        company = context.application.bot_data.get('company')
        try:
            fondo = await sync_to_async(_fondo_cassa_sync)(company)
        except Exception as exc:
            await update.message.reply_text(f"Impossibile leggere il fondo cassa: {exc}")
            return
        await update.message.reply_text(f"Saldo fondo cassa: {_money_text(fondo)}")
        return

    if SALDO_QUERY_RE.match(text):
        company = context.application.bot_data.get('company')
        try:
            saldo = await sync_to_async(_saldo_cassa_sync)(company)
        except Exception as exc:
            await update.message.reply_text(f"Impossibile leggere il saldo cassa: {exc}")
            return
        await update.message.reply_text(f"Saldo contanti in cassa: {_money_text(saldo)}")
        return

    if _spicci_session(context):
        session = _spicci_session(context)
        if session.get('step') == STEP_SPICCI_AMOUNT:
            try:
                importo = _parse_amount(text)
            except ValueError:
                await update.message.reply_text(
                    f"Importo non valido.\n\n{SPICCI_NEEDS_AMOUNT}"
                )
                return
            if importo <= 0:
                await update.message.reply_text(
                    f"L'importo deve essere maggiore di zero.\n\n{SPICCI_NEEDS_AMOUNT}"
                )
                return
            user = update.message.from_user
            operator = user.username or user.first_name or 'Telegram'
            company = context.application.bot_data.get('company')
            movimento_date = await sync_to_async(message_local_date)(update)
            from reconciliation.models import MovimentoCassa
            parsed_mov = {
                'importo': importo,
                'descrizione': session.get('descrizione') or 'Spicci',
                'tipo': MovimentoCassa.TIPO_USCITA,
            }
            try:
                movimento, _, saldo_dopo = await sync_to_async(save_movimento_from_telegram)(
                    company,
                    operator,
                    parsed_mov,
                    movimento_date,
                )
            except Exception as exc:
                await update.message.reply_text(f"Movimento non registrato: {exc}")
                context.user_data.pop('spicci_session', None)
                return
            context.user_data.pop('spicci_session', None)
            await update.message.reply_text(
                "Uscita registrata in myTab.\n\n"
                f"Tipo: {movimento.get_tipo_display()}\n"
                f"Descrizione: {movimento.note}\n"
                f"Importo: -{_money_text(float(movimento.importo))}\n"
                f"Data: {movimento.date.strftime('%d/%m/%Y')}\n"
                f"Operatore: {movimento.operator}\n\n"
                "Contanti aggiornati. Lo trovi in Movimenti cassa."
            )
            await update.message.reply_text(f"Saldo cassa attuale: {_money_text(saldo_dopo)}")
            return

    if _versamento_session(context):
        session = _versamento_session(context)
        if session.get('step') == STEP_VERSAMENTO_AMOUNT:
            try:
                importo = _parse_amount(text)
            except ValueError:
                await update.message.reply_text(
                    f"Importo non valido.\n\n{VERSAMENTO_NEEDS_AMOUNT}"
                )
                return
            if importo <= 0:
                await update.message.reply_text(
                    f"L'importo deve essere maggiore di zero.\n\n{VERSAMENTO_NEEDS_AMOUNT}"
                )
                return
            session['importo_versato'] = importo
            session['step'] = STEP_VERSAMENTO_DATE
            await _ask_versamento_date(update, importo)
            return
        try:
            versamento_date = _parse_versamento_date(text)
        except ValueError:
            await update.message.reply_text(
                "Data non valida.\n\n"
                "Rispondi «sì» per usare la data odierna oppure scrivi la data in formato gg/mm."
            )
            return
        await _complete_versamento(update, context, versamento_date)
        return

    if _preleva_fondo_session(context):
        destinazione = parse_preleva_destinazione(text)
        if not destinazione:
            await update.message.reply_text(PRELEVA_DEST_PROMPT)
            return
        await _complete_preleva_fondo(update, context, destinazione)
        return

    if await _try_register_fondo_command(update, context, text):
        return

    if await _try_start_versamento(update, context, text):
        return

    if await _try_register_spicci(update, context, text):
        return

    if await _try_register_movimento_entrata(update, context, text):
        return

    session = context.user_data.setdefault('draft_session', _initial_session())
    if not session.get('photos'):
        await update.message.reply_text("Prima invia almeno una foto della chiusura cassa.")
        return

    company = context.application.bot_data.get('company')
    limits = await sync_to_async(_acquisition_limits_sync)(company)
    photo_count = len(session['photos'])

    try:
        amount = _parse_amount(update.message.text)
    except ValueError:
        if session.get('step') in (STEP_AWAITING_PHOTOS, STEP_AWAITING_POS):
            await update.message.reply_text(
                "Importo non valido. Scrivilo così: 1240,00\n\n"
                "Oppure continua a inviare le foto della chiusura "
                "(foglio e report in qualsiasi ordine)."
            )
        else:
            await update.message.reply_text("Importo non valido. Scrivilo così: 1240,00")
        return

    if session.get('step') in (STEP_AWAITING_PHOTOS, STEP_AWAITING_POS):
        if not _is_valid_photo_count(limits['mode'], photo_count):
            await update.message.reply_text(
                _photo_count_error(limits['mode'], photo_count)
            )
            return
        session['pag_pos_reale'] = amount
        session['step'] = STEP_AWAITING_SCASSETTO
        await update.message.reply_text("Inserisci l'importo scassettato")
        return

    if session.get('step') != STEP_AWAITING_SCASSETTO:
        await update.message.reply_text(
            _photo_guidance(limits['mode'], photo_count, limits['max'])
        )
        return

    totale_scassettato = amount
    pag_pos_reale = session.get('pag_pos_reale')
    if pag_pos_reale is None:
        await update.message.reply_text("Inserisci totale POS reale")
        session['step'] = STEP_AWAITING_POS
        return

    user = update.message.from_user
    operator = user.username or user.first_name or 'Telegram'
    company = context.application.bot_data.get('company')
    await sync_to_async(_save_draft_sync)(
        company,
        operator,
        update.message.chat_id,
        session['photos'],
        pag_pos_reale,
        totale_scassettato,
    )
    photo_count = len(session['photos'])
    _reset(context)

    await update.message.reply_text(
        "Foglio cassa registrato in myTab.\n\n"
        f"Foto: {photo_count}\n"
        f"POS reale: {_money_text(pag_pos_reale)}\n"
        f"Totale scassettato: {_money_text(totale_scassettato)}\n\n"
        "Gli utenti myTab riceveranno una notifica push e un messaggio Telegram (se configurato)."
    )


def run_bot():
    while True:
        token = _get_telegram_token()
        if not token:
            print("Token Telegram non configurato. Nuovo controllo tra 30 secondi.")
            time.sleep(30)
            continue

        company = _company_for_token(token)
        if not company:
            print("Nessuna azienda disponibile per il bot Telegram. Nuovo controllo tra 30 secondi.")
            time.sleep(30)
            continue

        app = ApplicationBuilder().token(token).post_init(_post_init).build()
        app.bot_data['telegram_token'] = token
        app.bot_data['company'] = company
        app.bot_data['restart_marker'] = _get_restart_marker_sync(company)
        app.add_handler(CommandHandler("start", start))
        app.add_handler(CommandHandler("aiuto", aiuto))
        app.add_handler(CommandHandler("help", aiuto))
        app.add_handler(CommandHandler("annulla", cancel))
        app.add_handler(CommandHandler("saldo", saldo_cassa))
        app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
        app.add_handler(MessageHandler(filters.Document.IMAGE, handle_document))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

        print(f"Telegram bot myTab avviato per azienda: {company.denominazione}.")
        app.run_polling()


if __name__ == '__main__':
    run_bot()
