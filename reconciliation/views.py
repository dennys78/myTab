from __future__ import annotations

import json
import base64
import copy
import io
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as date_cls
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from django.http import FileResponse, JsonResponse
from django.core.files.base import ContentFile
from django.db import close_old_connections
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.db import transaction
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout, update_session_auth_hash
from django.contrib.auth.models import User
from difflib import get_close_matches
from .models import (
    AcquisitionDraft,
    AcquisitionDraftImage,
    BankTransaction,
    CashClosure,
    CashClosureImage,
    CashClosureItem,
    Company,
    Department,
    AppSetting,
    UserProfile,
    Versamento,
    MovimentoCassa,
    FondoCassaMovimento,
    PushSubscription,
)
from .nav_permissions import default_sidebar_menu, normalize_sidebar_menu
from .company_scope import (
    bind_company,
    create_company_for_user,
    ensure_user_membership,
    get_active_company,
    get_user_assigned_company,
    is_admin_user,
    provision_default_membership,
    serialize_company,
    set_active_company,
    set_user_company,
    user_companies,
)
from .ocr_parser import parse_closure_receipt
import pytesseract
from PIL import Image, ImageEnhance, ImageOps


MONEY_ZERO = Decimal('0.00')


def _money(value, default=MONEY_ZERO):
    if value in (None, ''):
        return default
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError(f'Importo non valido: {value}')
    from .closure_reports import parse_amount

    return parse_amount(value, default)


def _money_number(value):
    return float(_money(value))


# ── AUTH HELPERS ─────────────────────────────────────────────────────────────

def _is_admin(user):
    return is_admin_user(user)


def _get_user_sidebar_menu(user):
    is_admin = _is_admin(user)
    try:
        menu = user.profile.sidebar_menu
    except UserProfile.DoesNotExist:
        return default_sidebar_menu(is_admin)
    if menu:
        return normalize_sidebar_menu(menu, is_admin)
    return default_sidebar_menu(is_admin)


def _set_user_sidebar_menu(user, menu_ids):
    is_admin = _is_admin(user)
    normalized = normalize_sidebar_menu(menu_ids, is_admin)
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.sidebar_menu = normalized
    profile.save(update_fields=['sidebar_menu'])
    return normalized


def _user_receives_notifications(user):
    from .user_notifications import user_receives_notifications
    return user_receives_notifications(user)


def _set_user_receive_notifications(user, enabled):
    from .user_notifications import set_user_receive_notifications
    return set_user_receive_notifications(user, enabled)


def _user_info(user, request=None):
    info = {
        'id': user.id,
        'username': user.username,
        'role': 'amministratore' if _is_admin(user) else 'utente',
        'sidebar_menu': _get_user_sidebar_menu(user),
        'receive_notifications': _user_receives_notifications(user),
    }
    assigned = get_user_assigned_company(user)
    info['assigned_company'] = serialize_company(assigned)
    if request is not None:
        company = get_active_company(request)
        info['company'] = serialize_company(company)
        info['active_company_id'] = company.id if company else None
        info['can_switch_company'] = _is_admin(user)
        if _is_admin(user):
            info['companies'] = [serialize_company(c) for c in user_companies(user)]
        elif assigned:
            info['companies'] = [serialize_company(assigned)]
        else:
            info['companies'] = []
    return info

def require_auth(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'status': 'error', 'error': 'Non autenticato'}, status=401)
        return view_func(request, *args, **kwargs)
    return wrapper

def require_admin(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'status': 'error', 'error': 'Non autenticato'}, status=401)
        if not _is_admin(request.user):
            return JsonResponse({'status': 'error', 'error': 'Accesso negato'}, status=403)
        return view_func(request, *args, **kwargs)
    return wrapper


def _can_view_closures(user):
    if _is_admin(user):
        return True
    menu = _get_user_sidebar_menu(user)
    return 'chiusure' in menu or 'dashboard' in menu


def require_closures_view(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'status': 'error', 'error': 'Non autenticato'}, status=401)
        if not _can_view_closures(request.user):
            return JsonResponse({'status': 'error', 'error': 'Accesso negato'}, status=403)
        return view_func(request, *args, **kwargs)
    return wrapper


# ── AUTH VIEWS ───────────────────────────────────────────────────────────────

def api_login(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa POST'}, status=405)
    try:
        data = json.loads(request.body)
        username = data.get('username', '').strip()
        password = data.get('password', '').strip()
        user = authenticate(request, username=username, password=password)
        if user is None:
            return JsonResponse({'status': 'error', 'error': 'Username o password errati'}, status=401)
        auth_login(request, user)
        get_active_company(request)
        return JsonResponse({'status': 'success', 'data': _user_info(user, request)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)

def api_logout(request):
    auth_logout(request)
    return JsonResponse({'status': 'success'})

@ensure_csrf_cookie
def api_me(request):
    if not request.user.is_authenticated:
        return JsonResponse({'status': 'error', 'error': 'Non autenticato'}, status=401)
    return JsonResponse({'status': 'success', 'data': _user_info(request.user, request)})


# ── GESTIONE UTENTI (solo amministratori) ────────────────────────────────────

@require_admin
def api_users_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    users = User.objects.all().order_by('username')
    return JsonResponse({'status': 'success', 'data': [_user_info(u) for u in users]})

@require_admin
def api_user_create(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        username = data.get('username', '').strip()
        password = data.get('password', '').strip()
        role = data.get('role', 'utente')
        if not username or not password:
            return JsonResponse({'status': 'error', 'error': 'Username e password obbligatori'})
        if User.objects.filter(username=username).exists():
            return JsonResponse({'status': 'error', 'error': 'Username già in uso'})
        user = User(username=username, is_staff=(role == 'amministratore'))
        user.set_password(password)
        user.save()
        if role == 'amministratore':
            set_user_company(user, None)
        else:
            company_id = data.get('company_id')
            if not company_id:
                user.delete()
                return JsonResponse({'status': 'error', 'error': 'Seleziona un\'azienda per l\'operatore'})
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                user.delete()
                return JsonResponse({'status': 'error', 'error': 'Azienda non valida'})
            company = Company.objects.filter(id=company_id).first()
            if not company:
                user.delete()
                return JsonResponse({'status': 'error', 'error': 'Azienda non valida'})
            set_user_company(user, company)
        if 'sidebar_menu' in data:
            _set_user_sidebar_menu(user, data.get('sidebar_menu'))
        else:
            _set_user_sidebar_menu(user, default_sidebar_menu(user.is_staff))
        if 'receive_notifications' in data:
            _set_user_receive_notifications(user, bool(data.get('receive_notifications')))
        return JsonResponse({'status': 'success', 'data': _user_info(user, request)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)

@require_admin
def api_user_delete(request, user_id):
    if request.method != 'DELETE':
        return JsonResponse({'status': 'error'}, status=405)
    if user_id == request.user.id:
        return JsonResponse({'status': 'error', 'error': 'Non puoi eliminare te stesso'})
    try:
        User.objects.get(id=user_id).delete()
        return JsonResponse({'status': 'success'})
    except User.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Utente non trovato'}, status=404)

@require_admin
def api_user_change_password(request, user_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        password = data.get('password', '').strip()
        if not password:
            return JsonResponse({'status': 'error', 'error': 'Password obbligatoria'})
        user = User.objects.get(id=user_id)
        user.set_password(password)
        user.save()
        return JsonResponse({'status': 'success'})
    except User.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Utente non trovato'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_user_update(request, user_id):
    if request.method not in ['POST', 'PUT']:
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        user = User.objects.get(id=user_id)

        username = data.get('username', user.username).strip()
        password = data.get('password', '').strip()
        role = data.get('role', 'amministratore' if user.is_staff else 'utente')

        if not username:
            return JsonResponse({'status': 'error', 'error': 'Username obbligatorio'})
        if User.objects.exclude(id=user.id).filter(username=username).exists():
            return JsonResponse({'status': 'error', 'error': 'Username già in uso'})

        user.username = username
        was_admin = user.is_staff
        user.is_staff = role == 'amministratore'
        if password:
            user.set_password(password)
        user.save()
        if user.is_staff:
            set_user_company(user, None)
        else:
            company_id = data.get('company_id')
            if company_id:
                company = Company.objects.filter(id=int(company_id)).first()
                if not company:
                    return JsonResponse({'status': 'error', 'error': 'Azienda non valida'})
                set_user_company(user, company)
            elif not get_user_assigned_company(user):
                return JsonResponse({'status': 'error', 'error': 'Seleziona un\'azienda per l\'operatore'})
        if 'sidebar_menu' in data:
            _set_user_sidebar_menu(user, data.get('sidebar_menu'))
        elif was_admin != user.is_staff:
            _set_user_sidebar_menu(user, default_sidebar_menu(user.is_staff))
        if 'receive_notifications' in data:
            _set_user_receive_notifications(user, bool(data.get('receive_notifications')))
        if user.id == request.user.id and password:
            update_session_auth_hash(request, user)
        return JsonResponse({'status': 'success', 'data': _user_info(user, request)})
    except User.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Utente non trovato'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ── AZIENDE ───────────────────────────────────────────────────────────────────

@require_auth
def api_companies_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    companies = user_companies(request.user)
    active = get_active_company(request)
    return JsonResponse({
        'status': 'success',
        'active_company_id': active.id if active else None,
        'data': [serialize_company(c) for c in companies],
    })


@require_admin
def api_companies_switch(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body or '{}')
        company_id = data.get('company_id')
        if not company_id or not set_active_company(request, int(company_id)):
            return JsonResponse({'status': 'error', 'error': 'Azienda non valida'}, status=400)
        company = get_active_company(request)
        return JsonResponse({'status': 'success', 'data': serialize_company(company)})
    except (TypeError, ValueError):
        return JsonResponse({'status': 'error', 'error': 'Azienda non valida'}, status=400)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_companies_create(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body or '{}')
        denominazione = data.get('denominazione', '').strip()
        if not denominazione:
            return JsonResponse({'status': 'error', 'error': 'Denominazione obbligatoria'})
        company = create_company_for_user(
            request.user,
            denominazione=denominazione,
            indirizzo=data.get('indirizzo', '').strip(),
            piva=data.get('piva', '').strip(),
        )
        from .ai_acquisition import set_ai_acquisition_file_mode, AI_ACQUISITION_MODE_FIVE, AI_ACQUISITION_MODE_TWO

        mode = str(data.get('ai_acquisition_file_mode', AI_ACQUISITION_MODE_FIVE)).strip()
        if mode not in {AI_ACQUISITION_MODE_TWO, AI_ACQUISITION_MODE_FIVE}:
            mode = AI_ACQUISITION_MODE_FIVE
        set_ai_acquisition_file_mode(company, mode)
        if 'portale_auto_su_chiusura' in data:
            from .portale_giornata import set_portale_auto_su_chiusura
            set_portale_auto_su_chiusura(company, bool(data.get('portale_auto_su_chiusura')))
        set_active_company(request, company.id)
        return JsonResponse({
            'status': 'success',
            'data': serialize_company(company),
            'active_company_id': company.id,
            'companies': [serialize_company(c) for c in user_companies(request.user)],
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_companies_update(request, company_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company = user_companies(request.user).filter(id=company_id).first()
        if not company:
            return JsonResponse({'status': 'error', 'error': 'Azienda non trovata'}, status=404)
        data = json.loads(request.body or '{}')
        denominazione = data.get('denominazione', '').strip()
        if not denominazione:
            return JsonResponse({'status': 'error', 'error': 'Denominazione obbligatoria'})
        company.denominazione = denominazione
        company.indirizzo = data.get('indirizzo', '').strip()
        company.piva = data.get('piva', '').strip()
        company.save()
        if 'ai_acquisition_file_mode' in data:
            from .ai_acquisition import set_ai_acquisition_file_mode

            set_ai_acquisition_file_mode(company, data.get('ai_acquisition_file_mode'))
        if 'portale_auto_su_chiusura' in data:
            from .portale_giornata import set_portale_auto_su_chiusura

            set_portale_auto_su_chiusura(company, bool(data.get('portale_auto_su_chiusura')))
        active = get_active_company(request)
        return JsonResponse({
            'status': 'success',
            'data': serialize_company(company),
            'active_company_id': active.id if active else None,
            'companies': [serialize_company(c) for c in user_companies(request.user)],
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _preprocess(img):
    img = img.convert('L')
    img = ImageEnhance.Contrast(img).enhance(2.0)
    img = ImageEnhance.Sharpness(img).enhance(2.0)
    return img


def _prepare_ai_image(file_bytes, *, max_side=1600, quality=82):
    """
    Normalizza foto (HEIC/JPEG/PNG) in JPEG per le API vision.
    Evita errori post-decodifica quando le foto arrivano dalla fotocamera del telefono.
    """
    if not file_bytes:
        raise ValueError('File immagine vuoto.')
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode != 'RGB':
            img = img.convert('RGB')
        buf = io.BytesIO()
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        img.save(buf, format='JPEG', quality=quality, optimize=True)
        normalized = buf.getvalue()
        if not normalized:
            raise ValueError('conversione JPEG fallita')
        b64 = base64.standard_b64encode(normalized).decode('utf-8')
        return 'image/jpeg', b64, normalized
    except Exception as exc:
        raise ValueError(
            f'Immagine non leggibile ({exc}). Riprova scattando di nuovo o importa JPG/PNG dalla galleria.'
        ) from exc


def _prepare_ai_image_for_provider(file_bytes, provider='gemini'):
    """Gemini: qualità OCR. Groq: più compresso (TPM)."""
    if provider == 'groq':
        return _prepare_ai_image(file_bytes, max_side=1400, quality=75)
    return _prepare_ai_image(file_bytes, max_side=1600, quality=80)


def _shrink_images_for_ai(images, *, max_side=1024, quality=65):
    """Ricomprime le immagini prima della chiamata vision (stesso path per Groq/Gemini)."""
    shrunk = []
    for image in images:
        raw = base64.standard_b64decode(image['b64'])
        mime, b64, _ = _prepare_ai_image(raw, max_side=max_side, quality=quality)
        shrunk.append({'mime': mime, 'b64': b64})
    return shrunk


def _shrink_images_for_gemini(images, *, max_side=1024, quality=65):
    return _shrink_images_for_ai(images, max_side=max_side, quality=quality)


def _shrink_images_for_groq(images, *, max_side=1024, quality=65):
    return _shrink_images_for_ai(images, max_side=max_side, quality=quality)


def _is_timeout_error(exc):
    if isinstance(exc, TimeoutError):
        return True
    try:
        import socket
        if isinstance(exc, socket.timeout):
            return True
    except Exception:
        pass
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, 'reason', None)
        if isinstance(reason, TimeoutError):
            return True
        try:
            import socket
            if isinstance(reason, socket.timeout):
                return True
        except Exception:
            pass
    msg = str(exc).lower()
    return (
        'timed out' in msg
        or 'timeout' in msg
        or 'read operation timed out' in msg
        or 'the read operation timed out' in msg
    )


def _is_rate_limit_error(exc):
    if isinstance(exc, urllib.error.HTTPError) and exc.code in {413, 429}:
        return True
    msg = str(exc).lower()
    return (
        '429' in msg
        or '413' in msg
        or 'too many requests' in msg
        or 'rate_limit' in msg
        or 'rate limit' in msg
        or 'request too large' in msg
        or 'tokens per minute' in msg
    )


def _is_request_too_large_error(exc):
    msg = str(exc).lower()
    return (
        '413' in msg
        or 'request too large' in msg
        or 'tokens per minute' in msg
        or ('tpm' in msg and 'limit' in msg)
    )


def _resolve_dept(name: str, known: list) -> str | None:
    """Canonical department name for `name` from the known list.

    Priority:
    1. Exact match
    2. A known dept is a prefix of `name` (≥5 chars) — handles
       'LOTTOMATICA(LOTTO + 10&LOTTO)' → 'LOTTOMATICA'
    3. Fuzzy match with cutoff 0.3
    """
    name = _dept_name(name)
    if not known or not name:
        return None
    normalized_known = { _dept_name(k): _dept_name(k) for k in known if _dept_name(k) }
    if name in normalized_known:
        return normalized_known[name]
    for k in known:
        candidate = _dept_name(k)
        if len(candidate) >= 5 and (name.startswith(candidate) or candidate.startswith(name)):
            return candidate
    matches = get_close_matches(name, list(normalized_known.keys()), n=1, cutoff=0.3)
    return normalized_known[matches[0]] if matches else None


def _dept_name(value):
    return re.sub(r'\s+', ' ', str(value or '').strip()).upper()


def _utile_pct(value):
    """Percentuale di utile sul venduto, da 0 a 100."""
    if value in (None, ''):
        return Decimal('0.00')
    text = str(value).strip().replace(',', '.')
    try:
        pct = Decimal(text)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('Percentuale utile non valida.')
    if pct < 0 or pct > 100:
        raise ValueError('La percentuale utile deve essere tra 0 e 100.')
    return pct.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _department_payload(dept):
    return {
        'id': dept.id,
        'name': _dept_name(dept.name),
        'utile_pct': float(dept.utile_pct or 0),
    }


def _department_for_import(raw_name, known_depts, company, create_missing=False):
    dept_name = _dept_name(raw_name)
    if not dept_name or dept_name == 'REPARTO SCONOSCIUTO':
        return 'REPARTO SCONOSCIUTO'

    resolved = _resolve_dept(dept_name, known_depts)
    if resolved:
        return resolved

    if create_missing:
        Department.objects.get_or_create(company=company, name=dept_name)
        known_depts.append(dept_name)
    return dept_name


def _copy_draft_images_to_closure(draft, closure):
    for index, draft_image in enumerate(draft.images.all(), start=1):
        try:
            with draft_image.image.open('rb') as img:
                image_bytes = img.read()
        except FileNotFoundError:
            continue
        name = os.path.basename(draft_image.image.name) or f'draft_{draft.id}_{index}.jpg'
        CashClosureImage.objects.create(
            closure=closure,
            source=draft.source,
            image=ContentFile(image_bytes, name=name),
        )
        draft_image.image.delete(save=False)
        draft_image.delete()


def _create_upload_draft(request, company, source='web'):
    draft = AcquisitionDraft.objects.create(
        company=company,
        source=source,
        operator=request.user.username,
    )
    for index, file_key in enumerate(request.FILES, start=1):
        uploaded = request.FILES[file_key]
        AcquisitionDraftImage.objects.create(
            draft=draft,
            image=ContentFile(uploaded.read(), name=f'{source}_{request.user.id}_{draft.id}_{index}_{uploaded.name}'),
        )
    return draft


@require_auth
def api_insert_closure(request):
    if request.method == 'POST':
        company, err = bind_company(request)
        if err:
            return err
        try:
            data = json.loads(request.body)
            
            date_str = data.get('date')
            operator = request.user.username
            summary = data.get('summary', {})
            items = data.get('items', [])
            
            if not date_str:
                return JsonResponse({'error': 'Campo "date" obbligatorio (Formato YYYY-MM-DD)'}, status=400)
                
            parsed_date = parse_date(date_str)
            if not parsed_date:
                return JsonResponse({'error': 'Formato data non valido, usa YYYY-MM-DD'}, status=400)

            from_tabauno = bool(data.get('from_tabauno'))
            verifiche = data.get('tabauno_verifiche') if from_tabauno else None
            existing = None
            if from_tabauno:
                existing = CashClosure.objects.filter(company=company, date=parsed_date).order_by('id').first()
                if existing and not data.get('replace_existing'):
                    return JsonResponse({
                        'status': 'exists',
                        'id': existing.id,
                        'error': 'Esiste già una chiusura per questa data.',
                    }, status=409)

            with transaction.atomic():
                draft = None
                draft_id = data.get('draft_id')
                if draft_id:
                    draft = AcquisitionDraft.objects.prefetch_related('images').filter(id=draft_id, company=company, status='pending').first()

                if existing:
                    closure = existing
                    closure.operator = operator
                    closure.submitted_by = draft.operator if draft else (closure.submitted_by or '')
                    closure.contanti = _money(summary.get('contanti'))
                    closure.pag_pos = _money(summary.get('pag_pos'))
                    closure.cassa_auto = _money(summary.get('cassa_auto'))
                    closure.reso_cont = _money(summary.get('reso_cont'))
                    closure.reso_auto = _money(summary.get('reso_auto'))
                    closure.distrib = _money(summary.get('distrib'))
                    closure.totale_generale = _money(summary.get('totale'))
                    closure.totale_cassetto = _money(summary.get('totale_cassetto'))
                    closure.differenza = _money(summary.get('differenza'))
                    closure.tabauno_verifiche = verifiche
                    closure.save()
                    closure.items.all().delete()
                else:
                    closure = CashClosure.objects.create(
                        company=company,
                        date=parsed_date,
                        operator=operator,
                        submitted_by=draft.operator if draft else '',
                        contanti=_money(summary.get('contanti')),
                        pag_pos=_money(summary.get('pag_pos')),
                        cassa_auto=_money(summary.get('cassa_auto')),
                        reso_cont=_money(summary.get('reso_cont')),
                        reso_auto=_money(summary.get('reso_auto')),
                        distrib=_money(summary.get('distrib')),
                        totale_generale=_money(summary.get('totale')),
                        totale_cassetto=_money(summary.get('totale_cassetto')),
                        differenza=_money(summary.get('differenza')),
                        tabauno_verifiche=verifiche,
                    )

                # Auto-popola archivio reparti e inserisce le righe
                known_depts = list(Department.objects.filter(company=company).values_list('name', flat=True))
                for item in items:
                    dept_name = _department_for_import(
                        item.get('descrizione', ''),
                        known_depts,
                        company,
                        create_missing=True,
                    )

                    CashClosureItem.objects.create(
                        closure=closure,
                        department_name=dept_name,
                        incomes=_money(item.get('entrate')),
                        expenses=abs(_money(item.get('uscite'))),
                        balance=_money(_money(item.get('entrate')) - abs(_money(item.get('uscite'))))
                    )

                if draft:
                    _copy_draft_images_to_closure(draft, closure)
                    AcquisitionDraft.objects.filter(id=draft.id, status='pending').update(
                        status='completed',
                        completed_at=timezone.now(),
                    )

            push_sent = 0
            push_devices = 0
            confirmation_message = ''
            saldo_cassa = float(_get_saldo_cassa(company))
            fondo_cassa = float(_get_fondo_cassa(company))
            try:
                from .draft_notifications import (
                    build_closure_incasso_summary,
                    build_closure_saved_message,
                    notify_closure_saved,
                    push_subscriptions_for_company,
                )
                push_devices = push_subscriptions_for_company(company).count()
                push_sent = notify_closure_saved(company, closure, items, summary, operator)
                incasso = build_closure_incasso_summary(items, summary or {})
                confirmation_message = build_closure_saved_message(
                    closure, incasso, operator=operator,
                    saldo_cassa=saldo_cassa, fondo_cassa=fondo_cassa,
                )
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Push riepilogo chiusura non inviata')

            return JsonResponse({
                'status': 'success',
                'message': f'Chiusura cassa inserita correttamente con {len(items)} voci.',
                'id': closure.id,
                'push_sent': push_sent,
                'push_devices': push_devices,
                'confirmation_message': confirmation_message,
                'saldo_cassa': saldo_cassa,
                'fondo_cassa': fondo_cassa,
            }, status=201)
            
        except json.JSONDecodeError:
            return JsonResponse({'error': 'JSON non valido'}, status=400)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
            
    return JsonResponse({'error': 'Metodo non consentito. Usa POST.'}, status=405)


@require_auth
def api_import_tabauno_closure(request):
    """Import diretto con sessione e CSRF. Il flusso del portale usa la coda agente."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito. Usa POST.'}, status=405)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)

    company, err = bind_company(request)
    if err:
        return err

    day = parse_date(str(data.get('data') or data.get('date') or ''))
    if not day:
        return JsonResponse({'status': 'error', 'error': 'Campo data obbligatorio (YYYY-MM-DD).'}, status=400)
    voci = data.get('voci')
    if not isinstance(voci, list):
        return JsonResponse({'status': 'error', 'error': 'Campo voci obbligatorio.'}, status=400)

    existing = CashClosure.objects.filter(company=company, date=day).order_by('id').first()
    if existing:
        return JsonResponse({'status': 'exists', 'id': existing.id, 'created': False})

    incasso = data.get('incasso') or {}
    totale = data.get('totale') or {}
    pagamenti = data.get('pagamenti') if isinstance(data.get('pagamenti'), dict) else None
    if pagamenti:
        contanti = _money(pagamenti.get('contanti'))
        pag_pos = _money(pagamenti.get('pag_pos'))
        cassa_auto = _money(pagamenti.get('cassa_auto'))
        reso_cont = _money(pagamenti.get('reso_cont'))
        reso_auto = _money(pagamenti.get('reso_auto'))
        distrib = _money(pagamenti.get('distrib'))
        totale_generale = _money(pagamenti.get('totale'))
    else:
        contanti = _money(incasso.get('contanti'))
        pag_pos = _money(incasso.get('pos'))
        cassa_auto = MONEY_ZERO
        reso_cont = MONEY_ZERO
        reso_auto = MONEY_ZERO
        distrib = MONEY_ZERO
        totale_generale = _money(totale.get('saldo'))
    with transaction.atomic():
        closure = CashClosure.objects.create(
            company=company,
            date=day,
            operator='TabaUno',
            submitted_by='TabaUno',
            contanti=contanti,
            pag_pos=pag_pos,
            cassa_auto=cassa_auto,
            reso_cont=reso_cont,
            reso_auto=reso_auto,
            distrib=distrib,
            totale_generale=totale_generale,
            totale_cassetto=MONEY_ZERO,
            differenza=MONEY_ZERO,
            tabauno_verifiche=data.get('verifiche') or None,
        )
        known_depts = list(Department.objects.filter(company=company).values_list('name', flat=True))
        for item in voci:
            dept_name = _department_for_import(
                item.get('descrizione', ''),
                known_depts,
                company,
                create_missing=True,
            )
            entrate = _money(item.get('entrate'))
            uscite = abs(_money(item.get('uscite')))
            CashClosureItem.objects.create(
                closure=closure,
                department_name=dept_name,
                incomes=entrate,
                expenses=uscite,
                balance=_money(entrate - uscite),
            )

    return JsonResponse({
        'status': 'success',
        'id': closure.id,
        'created': True,
        'verifiche': data.get('verifiche') or {},
    }, status=201)


@require_admin
def api_extract_closure(request):
    if request.method == 'POST':
        company, err = bind_company(request)
        if err:
            return err
        if not request.FILES:
            return JsonResponse({'error': 'Nessuna immagine fornita.'}, status=400)
            
        try:
            full_text = ""
            draft = AcquisitionDraft.objects.create(company=company, source='web', operator=request.user.username)
            for file_key in request.FILES:
                uploaded = request.FILES[file_key]
                file_bytes = uploaded.read()
                AcquisitionDraftImage.objects.create(
                    draft=draft,
                    image=ContentFile(file_bytes, name=f'web_{request.user.id}_{draft.id}_{file_key}_{uploaded.name}'),
                )
                img = Image.open(io.BytesIO(file_bytes))
                img = _preprocess(img)
                full_text += pytesseract.image_to_string(img, lang='ita', config='--psm 6') + "\n"

            parsed_data = parse_closure_receipt(full_text)
            date_str = parsed_data['date'].isoformat() if parsed_data['date'] else ""

            # Risolve nomi reparti contro archivio (exact → prefix → fuzzy)
            known = list(Department.objects.filter(company=company).values_list('name', flat=True))
            for item in parsed_data['items']:
                resolved = _resolve_dept(item['descrizione'], known)
                if resolved:
                    item['descrizione'] = resolved
                else:
                    item['descrizione'] = _dept_name(item['descrizione'])

            # Dedup post-resolve: nomi diversi convergono sullo stesso canonico
            seen: dict = {}
            for item in parsed_data['items']:
                name = item['descrizione']
                if name not in seen:
                    seen[name] = item
                elif seen[name]['entrate'] == 0 and seen[name]['uscite'] == 0:
                    seen[name] = item
            parsed_data['items'] = list(seen.values())

            response_data = {
                'date': date_str,
                'operator': 'Sistema Esterno',
                'summary': {
                    'contanti':   parsed_data['contanti'],
                    'pag_pos':    parsed_data['pag_pos'],
                    'cassa_auto': parsed_data['cassa_auto'],
                    'reso_cont':  parsed_data['reso_cont'],
                    'reso_auto':  parsed_data['reso_auto'],
                    'distrib':    parsed_data['distrib'],
                    'totale':     parsed_data['total_in'],
                },
                'items': parsed_data['items'],
                'raw_text': full_text,
                'draft_id': draft.id,
                'images': [{
                    'id': image.id,
                    'url': f'/api/acquisition-draft-images/{image.id}/view/',
                } for image in draft.images.all()],
            }

            return JsonResponse({'status': 'success', 'data': response_data})

        except Exception as e:
            return JsonResponse({'error': f"Errore elaborazione immagine: {str(e)}"}, status=500)

    return JsonResponse({'error': 'Metodo non consentito. Usa POST.'}, status=405)

@require_closures_view
def api_list_closures(request):
    if request.method == 'GET':
        company, err = bind_company(request)
        if err:
            return err
        closures = CashClosure.objects.filter(company=company).prefetch_related('items', 'images')
        data = []
        for c in closures:
            items = []
            for item in c.items.all():
                items.append({
                    'id': item.id,
                    'descrizione': _dept_name(item.department_name),
                    'entrate': float(item.incomes),
                    'uscite': float(item.expenses),
                    'saldo': float(item.balance)
                })
            
            data.append({
                'id': c.id,
                'date': c.date.isoformat(),
                'operator': c.operator,
                'submitted_by': c.submitted_by,
                'image_count': c.images.count(),
                'images': [{
                    'id': image.id,
                    'url': f'/api/closure-images/{image.id}/view/',
                    'source': image.source,
                    'created_at': image.created_at.isoformat(),
                } for image in c.images.all()],
                'summary': {
                    'contanti': float(c.contanti),
                    'pag_pos': float(c.pag_pos),
                    'cassa_auto': float(c.cassa_auto),
                    'reso_cont': float(c.reso_cont),
                    'reso_auto': float(c.reso_auto),
                    'distrib': float(c.distrib),
                    'totale': float(c.totale_generale),
                    'totale_cassetto': float(c.totale_cassetto),
                    'differenza': float(c.differenza),
                },
                'tabauno_verifiche': c.tabauno_verifiche,
                'items': items
            })
            
        return JsonResponse({'status': 'success', 'data': data})
        
    return JsonResponse({'error': 'Metodo non consentito. Usa GET.'}, status=405)
@require_admin
def api_update_closure(request, closure_id):
    if request.method in ['POST', 'PUT']:
        try:
            company, err = bind_company(request)
            if err:
                return err
            closure = CashClosure.objects.get(id=closure_id, company=company)
            data = json.loads(request.body)
            # Aggiorna solo se presenti nel payload
            if 'contanti' in data: closure.contanti = _money(data['contanti'])
            if 'pag_pos' in data: closure.pag_pos = _money(data['pag_pos'])
            if 'cassa_auto' in data: closure.cassa_auto = _money(data['cassa_auto'])
            if 'reso_cont' in data: closure.reso_cont = _money(data['reso_cont'])
            if 'reso_auto' in data: closure.reso_auto = _money(data['reso_auto'])
            if 'distrib' in data: closure.distrib = _money(data['distrib'])
            if 'totale' in data: closure.totale_generale = _money(data['totale'])
            if 'totale_cassetto' in data: closure.totale_cassetto = _money(data['totale_cassetto'])

            deleted_item_ids = data.get('deleted_item_ids', [])
            if deleted_item_ids:
                CashClosureItem.objects.filter(id__in=deleted_item_ids, closure=closure).delete()

            items_data = data.get('items', [])
            for item_data in items_data:
                item_id = item_data.get('id')
                if item_id:
                    try:
                        item = CashClosureItem.objects.get(id=item_id, closure=closure)
                        if 'entrate' in item_data: item.incomes = _money(item_data['entrate'])
                        if 'uscite' in item_data: item.expenses = abs(_money(item_data['uscite']))
                        if 'saldo' in item_data:
                            item.balance = _money(item_data['saldo'])
                        elif 'entrate' in item_data or 'uscite' in item_data:
                            item.balance = _money(item.incomes) - _money(item.expenses)
                        if 'descrizione' in item_data: item.department_name = _dept_name(item_data['descrizione'])
                        item.save()
                    except CashClosureItem.DoesNotExist:
                        pass

            closure.differenza = _recalc_closure_differenza_for_update(
                closure,
                items_data,
                with_reports=data.get('with_reports'),
            )
            closure.save()

            return JsonResponse({
                'status': 'success',
                'message': 'Chiusura aggiornata correttamente.',
                'saldo_cassa': float(_get_saldo_cassa(company)),
                'summary': {
                    'contanti': float(closure.contanti),
                    'pag_pos': float(closure.pag_pos),
                    'cassa_auto': float(closure.cassa_auto),
                    'reso_cont': float(closure.reso_cont),
                    'reso_auto': float(closure.reso_auto),
                    'distrib': float(closure.distrib),
                    'totale': float(closure.totale_generale),
                    'totale_cassetto': float(closure.totale_cassetto),
                    'differenza': float(closure.differenza),
                },
            })
            
        except CashClosure.DoesNotExist:
            return JsonResponse({'error': 'Chiusura non trovata'}, status=404)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'JSON non valido'}, status=400)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
            
    return JsonResponse({'error': 'Metodo non consentito. Usa PUT o POST.'}, status=405)

@require_admin
def api_delete_closure(request, closure_id):
    if request.method == 'DELETE':
        try:
            company, err = bind_company(request)
            if err:
                return err
            closure = CashClosure.objects.get(id=closure_id, company=company)
            for image in closure.images.all():
                image.image.delete(save=False)
            closure.delete()
            return JsonResponse({'status': 'success', 'message': 'Chiusura eliminata correttamente.'})
        except CashClosure.DoesNotExist:
            return JsonResponse({'error': 'Chiusura non trovata'}, status=404)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
            
    return JsonResponse({'error': 'Metodo non consentito. Usa DELETE.'}, status=405)


@require_closures_view
def api_closure_image_view(request, image_id):
    company, err = bind_company(request)
    if err:
        return err
    try:
        image = CashClosureImage.objects.get(id=image_id, closure__company=company)
    except CashClosureImage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Immagine non trovata'}, status=404)
    return FileResponse(image.image.open('rb'))


@require_admin
def api_closure_images_upload(request, closure_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        closure = CashClosure.objects.get(id=closure_id, company=company)
    except CashClosure.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Chiusura non trovata'}, status=404)
    if not request.FILES:
        return JsonResponse({'status': 'error', 'error': 'Nessuna immagine fornita'}, status=400)

    created = []
    for file_key in request.FILES:
        uploaded = request.FILES[file_key]
        img = CashClosureImage.objects.create(
            closure=closure,
            source='manuale',
            image=uploaded,
        )
        created.append({
            'id': img.id,
            'url': f'/api/closure-images/{img.id}/view/',
            'source': img.source,
            'created_at': img.created_at.isoformat(),
        })
    return JsonResponse({'status': 'success', 'data': created})


@require_admin
def api_closure_image_delete(request, image_id):
    if request.method != 'DELETE':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        image = CashClosureImage.objects.get(id=image_id, closure__company=company)
    except CashClosureImage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Immagine non trovata'}, status=404)
    image.image.delete(save=False)
    image.delete()
    return JsonResponse({'status': 'success'})


@require_auth
def api_acquisition_draft_image_view(request, image_id):
    company, err = bind_company(request)
    if err:
        return err
    try:
        image = AcquisitionDraftImage.objects.get(id=image_id, draft__company=company, draft__status='pending')
    except AcquisitionDraftImage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Immagine bozza non trovata'}, status=404)
    return FileResponse(image.image.open('rb'))


# ── REPARTI ──────────────────────────────────────────────────────────────────

@require_admin
def api_list_departments(request):
    if request.method == 'GET':
        company, err = bind_company(request)
        if err:
            return err
        data = [_department_payload(d) for d in Department.objects.filter(company=company)]
        return JsonResponse({'status': 'success', 'data': data})
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


@require_admin
def api_create_department(request):
    if request.method == 'POST':
        try:
            payload = json.loads(request.body)
            name = _dept_name(payload.get('name', ''))
            if not name:
                return JsonResponse({'error': 'Nome obbligatorio.'}, status=400)
            utile_pct = _utile_pct(payload.get('utile_pct', 0))
            company, err = bind_company(request)
            if err:
                return err
            dept, created = Department.objects.get_or_create(
                company=company,
                name=name,
                defaults={'utile_pct': utile_pct},
            )
            if not created and 'utile_pct' in payload:
                dept.utile_pct = utile_pct
                dept.save(update_fields=['utile_pct'])
            return JsonResponse(
                {'status': 'success', **_department_payload(dept)},
                status=201 if created else 200,
            )
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


@require_admin
def api_update_department(request, dept_id):
    if request.method in ['POST', 'PUT']:
        try:
            company, err = bind_company(request)
            if err:
                return err
            dept = Department.objects.get(id=dept_id, company=company)
            payload = json.loads(request.body)
            updates = []
            if 'name' in payload:
                name = _dept_name(payload.get('name', ''))
                if not name:
                    return JsonResponse({'error': 'Nome obbligatorio.'}, status=400)
                dept.name = name
                updates.append('name')
            if 'utile_pct' in payload:
                dept.utile_pct = _utile_pct(payload.get('utile_pct'))
                updates.append('utile_pct')
            if not updates:
                return JsonResponse({'error': 'Nessun dato da aggiornare.'}, status=400)
            dept.save(update_fields=updates)
            return JsonResponse({'status': 'success', **_department_payload(dept)})
        except Department.DoesNotExist:
            return JsonResponse({'error': 'Reparto non trovato.'}, status=404)
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


@require_admin
def api_delete_department(request, dept_id):
    if request.method == 'DELETE':
        try:
            company, err = bind_company(request)
            if err:
                return err
            Department.objects.get(id=dept_id, company=company).delete()
            return JsonResponse({'status': 'success'})
        except Department.DoesNotExist:
            return JsonResponse({'error': 'Reparto non trovato.'}, status=404)
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


# ── IMPOSTAZIONI ─────────────────────────────────────────────────────────────

GLOBAL_API_SETTING_KEYS = ('groq_api_key', 'gemini_api_key')


def _get_global_setting(key):
    env_map = {
        'groq_api_key': 'GROQ_API_KEY',
        'gemini_api_key': 'GEMINI_API_KEY',
    }
    env_val = os.environ.get(env_map.get(key, ''), '').strip()
    if env_val:
        return env_val
    row = AppSetting.objects.filter(key=key).exclude(value='').order_by('id').first()
    return row.value.strip() if row else ''


def _set_global_setting(key, value):
    value = (value or '').strip()
    for company in Company.objects.all():
        AppSetting.objects.update_or_create(
            company=company,
            key=key,
            defaults={'value': value},
        )


def _get_groq_key(company=None):
    return _get_global_setting('groq_api_key')


def _get_gemini_key(company=None):
    return _get_global_setting('gemini_api_key')


def _default_ai_provider():
    """Gemini di default se configurato (percorso 5/6 file); altrimenti Groq."""
    if _get_gemini_key():
        return 'gemini'
    if _get_groq_key():
        return 'groq'
    return 'gemini'


def _get_ai_provider(company):
    try:
        provider = AppSetting.objects.get(company=company, key='ai_acquisition_provider').value.strip().lower()
    except AppSetting.DoesNotExist:
        provider = ''
    return provider if provider in {'groq', 'gemini'} else _default_ai_provider()


def _resolve_ai_provider(user, company=None, override=None):
    """Motore IA aziendale: scelto dall'admin, uguale per tutti gli operatori."""
    chosen = str(override or '').strip().lower()
    if chosen in {'groq', 'gemini'}:
        return chosen
    if company is not None:
        return _get_ai_provider(company)
    return _default_ai_provider()


def _ai_provider_options(user, company=None):
    from .ai_acquisition import get_ai_acquisition_file_mode, max_acquisition_files_for_mode

    mode = get_ai_acquisition_file_mode(company)
    preferred = _resolve_ai_provider(user, company)
    effective = _effective_ai_provider(preferred)
    return {
        'provider': preferred,
        'effective_provider': effective,
        'can_change': bool(user and _is_admin(user)),
        'groq_configured': bool(_get_groq_key()),
        'gemini_configured': bool(_get_gemini_key()),
        'gemini_cooldown': _gemini_in_cooldown(),
        'ai_acquisition_file_mode': mode,
        'max_acquisition_files': max_acquisition_files_for_mode(mode),
        'strategy': (
            'Gemini: una sola lettura multi-foto → XML → regole in locale '
            '(Lotto/Sisal/Mooney/Gratta). Groq resta disponibile come alternativa.'
        ),
    }


def _rate_limit_message(provider):
    alt = 'Gemini' if provider == 'groq' else 'Groq'
    return (
        f'Limite richieste del servizio {provider.upper()}. '
        f'Il sistema proverà il failover automatico su {alt} se la chiave è configurata. '
        f'Altrimenti attendi un minuto oppure cambia motore in Impostazioni.'
    )


# Cooldown in-process: dopo 503/429 Gemini evita di ripremere l'API per N secondi
_gemini_cooldown_until = 0.0
_GEMINI_COOLDOWN_SEC = 120
_ai_session = threading.local()


def _mark_gemini_cooldown(seconds=None):
    global _gemini_cooldown_until
    _gemini_cooldown_until = time.time() + float(seconds or _GEMINI_COOLDOWN_SEC)


def _gemini_in_cooldown():
    return time.time() < _gemini_cooldown_until


def _reset_ai_session():
    _ai_session.forced_provider = None
    _ai_session.failover_note = None


def _force_session_provider(provider, note=None):
    _ai_session.forced_provider = provider
    if note:
        _ai_session.failover_note = note


def _session_provider(requested):
    forced = getattr(_ai_session, 'forced_provider', None)
    return forced or requested


def _is_capacity_error(exc, provider='gemini'):
    """Saturazione / 429 / 503 / messaggio di overload."""
    if _is_rate_limit_error(exc):
        return True
    if isinstance(exc, urllib.error.HTTPError) and exc.code in {429, 503}:
        return True
    msg = str(exc or '').lower()
    needles = (
        'sovraccarico',
        'alta domanda',
        'high demand',
        'unavailable',
        'resource_exhausted',
        '503',
        '429',
        'tpm',
        'rate limit',
        'timeout verso gemini',
    )
    if provider == 'gemini':
        return any(n in msg for n in needles)
    return any(n in msg for n in ('429', 'tpm', 'rate limit', 'rate_limit'))


def _effective_ai_provider(preferred):
    """Provider operativo in base a preferenza e chiavi disponibili."""
    preferred = preferred if preferred in {'groq', 'gemini'} else _default_ai_provider()
    groq_ok = bool(_get_groq_key())
    gemini_ok = bool(_get_gemini_key())

    if preferred == 'gemini':
        if gemini_ok:
            return 'gemini'
        return 'groq' if groq_ok else 'gemini'

    if preferred == 'groq':
        if groq_ok:
            return 'groq'
        return 'gemini' if gemini_ok else 'groq'

    return preferred


def _failover_provider(current):
    if current == 'gemini' and _get_groq_key():
        return 'groq'
    if current == 'groq' and _get_gemini_key() and not _gemini_in_cooldown():
        return 'gemini'
    return None


def _set_ai_provider(company, provider):
    provider = str(provider or '').strip().lower()
    if provider not in {'groq', 'gemini'}:
        raise ValueError('Provider IA non valido.')
    AppSetting.objects.update_or_create(
        company=company,
        key='ai_acquisition_provider',
        defaults={'value': provider},
    )


def _get_telegram_token(company):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        try:
            token = AppSetting.objects.get(company=company, key='telegram_bot_token').value.strip()
        except AppSetting.DoesNotExist:
            pass
    return token


def _get_setting_money(key, company):
    try:
        return _money(AppSetting.objects.get(company=company, key=key).value)
    except AppSetting.DoesNotExist:
        return MONEY_ZERO


def _get_setting_value(key, company, default=''):
    try:
        value = AppSetting.objects.get(company=company, key=key).value
    except AppSetting.DoesNotExist:
        return default
    text = str(value).strip()
    return text if text != '' else default


def _set_setting_money(key, value, company):
    AppSetting.objects.update_or_create(
        company=company,
        key=key,
        defaults={'value': str(_money(value))},
    )


def _get_telegram_chat_ids(company):
    from .user_notifications import telegram_chat_ids_for_company
    return telegram_chat_ids_for_company(company)


def _send_telegram_message(token, chat_id, text):
    data = urllib.parse.urlencode({
        'chat_id': chat_id,
        'text': text,
    }).encode('utf-8')
    req = urllib.request.Request(
        f'https://api.telegram.org/bot{token}/sendMessage',
        data=data,
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=8) as response:
        return response.status == 200


def _delete_image_objects(images):
    count = 0
    for image in list(images):
        image.image.delete(save=False)
        image.delete()
        count += 1
    return count


def _get_ricevute_progressive_counter(company):
    raw = (
        AppSetting.objects.filter(company=company, key='ricevute_progressive_counter')
        .values_list('value', flat=True)
        .first()
    )
    try:
        value = int(str(raw).strip()) if raw is not None else 0
    except (TypeError, ValueError):
        value = 0
    return max(0, value)


def _set_ricevute_progressive_counter(company, value):
    target = max(0, int(value))
    AppSetting.objects.update_or_create(
        company=company,
        key='ricevute_progressive_counter',
        defaults={'value': str(target)},
    )
    return target


@require_admin
def api_get_settings(request):
    if request.method == 'GET':
        company, err = bind_company(request)
        if err:
            return err
        return JsonResponse({
            'status': 'success',
            'data': {
                'groq_key_configured': bool(_get_groq_key(company)),
                'gemini_key_configured': bool(_get_gemini_key(company)),
                'ai_acquisition_provider': _resolve_ai_provider(request.user, company),
                'telegram_token_configured': bool(_get_telegram_token(company)),
                'smtp_host': _get_setting_value('smtp_host', company, ''),
                'smtp_port': _get_setting_value('smtp_port', company, '587'),
                'smtp_username': _get_setting_value('smtp_username', company, ''),
                'smtp_password_configured': bool(_get_setting_value('smtp_password', company, '')),
                'smtp_from_email': _get_setting_value('smtp_from_email', company, ''),
                'smtp_use_tls': _get_setting_value('smtp_use_tls', company, '1').lower() in {'1', 'true', 'yes', 'on'},
                'smtp_use_ssl': _get_setting_value('smtp_use_ssl', company, '0').lower() in {'1', 'true', 'yes', 'on'},
                'saldo_cassa': float(_get_saldo_cassa(company)),
                'fondo_cassa': float(_get_fondo_cassa(company)),
                'ricevute_progressive_counter': _get_ricevute_progressive_counter(company),
                'denominazione': company.denominazione,
                'indirizzo': company.indirizzo,
                'piva': company.piva,
                'active_company_id': company.id,
                'companies': [serialize_company(c) for c in user_companies(request.user)],
            },
        })
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


@require_admin
def api_save_settings(request):
    if request.method == 'POST':
        company, err = bind_company(request)
        if err:
            return err
        try:
            data = json.loads(request.body)
            key = data.get('groq_api_key', '').strip()
            if key:
                _set_global_setting('groq_api_key', key)

            gemini_key = data.get('gemini_api_key', '').strip()
            if gemini_key:
                _set_global_setting('gemini_api_key', gemini_key)

            telegram_token = data.get('telegram_bot_token', '').strip()
            if telegram_token:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='telegram_bot_token',
                    defaults={'value': telegram_token},
                )

            smtp_host = data.get('smtp_host')
            if smtp_host is not None:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_host',
                    defaults={'value': str(smtp_host).strip()},
                )

            smtp_port = data.get('smtp_port')
            if smtp_port is not None:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_port',
                    defaults={'value': str(smtp_port).strip() or '587'},
                )

            smtp_username = data.get('smtp_username')
            if smtp_username is not None:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_username',
                    defaults={'value': str(smtp_username).strip()},
                )

            smtp_password = data.get('smtp_password')
            if smtp_password is not None and str(smtp_password).strip():
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_password',
                    defaults={'value': str(smtp_password).strip()},
                )

            smtp_from_email = data.get('smtp_from_email')
            if smtp_from_email is not None:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_from_email',
                    defaults={'value': str(smtp_from_email).strip()},
                )

            if 'smtp_use_tls' in data:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_use_tls',
                    defaults={'value': '1' if bool(data.get('smtp_use_tls')) else '0'},
                )

            if 'smtp_use_ssl' in data:
                AppSetting.objects.update_or_create(
                    company=company,
                    key='smtp_use_ssl',
                    defaults={'value': '1' if bool(data.get('smtp_use_ssl')) else '0'},
                )

            if 'saldo_cassa' in data:
                target_saldo = _money(data['saldo_cassa'])
                _set_setting_money('saldo_cassa_adjustment', target_saldo - _get_saldo_cassa_base(company), company)

            if any(k in data for k in ('denominazione', 'indirizzo', 'piva')):
                if 'denominazione' in data:
                    denominazione = data.get('denominazione', '').strip()
                    if not denominazione:
                        return JsonResponse({'error': 'Denominazione obbligatoria'}, status=400)
                    company.denominazione = denominazione
                if 'indirizzo' in data:
                    company.indirizzo = data.get('indirizzo', '').strip()
                if 'piva' in data:
                    company.piva = data.get('piva', '').strip()
                company.save()

            if 'fondo_cassa' in data:
                target_fondo = _money(data['fondo_cassa'])
                delta = target_fondo - _get_fondo_cassa(company)
                if delta != MONEY_ZERO:
                    FondoCassaMovimento.objects.create(
                        company=company,
                        date=timezone.localdate(),
                        tipo=FondoCassaMovimento.TIPO_ENTRATA if delta > 0 else FondoCassaMovimento.TIPO_USCITA,
                        importo=abs(delta),
                        descrizione='Rettifica manuale da Impostazioni',
                    )

            if 'ricevute_progressive_counter' in data:
                raw_counter = data.get('ricevute_progressive_counter')
                try:
                    counter = int(raw_counter)
                except (TypeError, ValueError):
                    return JsonResponse({'error': 'Contatore ricevute non valido'}, status=400)
                if counter < 0:
                    return JsonResponse({'error': 'Il contatore non puo essere negativo'}, status=400)
                _set_ricevute_progressive_counter(company, counter)

            return JsonResponse({
                'status': 'success',
                'data': {
                    'saldo_cassa': float(_get_saldo_cassa(company)),
                    'fondo_cassa': float(_get_fondo_cassa(company)),
                    'smtp_host': _get_setting_value('smtp_host', company, ''),
                    'smtp_port': _get_setting_value('smtp_port', company, '587'),
                    'smtp_username': _get_setting_value('smtp_username', company, ''),
                    'smtp_password_configured': bool(_get_setting_value('smtp_password', company, '')),
                    'smtp_from_email': _get_setting_value('smtp_from_email', company, ''),
                    'smtp_use_tls': _get_setting_value('smtp_use_tls', company, '1').lower() in {'1', 'true', 'yes', 'on'},
                    'smtp_use_ssl': _get_setting_value('smtp_use_ssl', company, '0').lower() in {'1', 'true', 'yes', 'on'},
                    'ricevute_progressive_counter': _get_ricevute_progressive_counter(company),
                    'denominazione': company.denominazione,
                    'indirizzo': company.indirizzo,
                    'piva': company.piva,
                    'active_company_id': company.id,
                    'companies': [serialize_company(c) for c in user_companies(request.user)],
                },
            })
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    return JsonResponse({'error': 'Metodo non consentito.'}, status=405)


@require_admin
def api_reset_telegram_sessions(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito.'}, status=405)

    company, err = bind_company(request)
    if err:
        return err

    reset_at = timezone.now().isoformat()
    AppSetting.objects.update_or_create(
        company=company,
        key='telegram_reset_sessions_at',
        defaults={'value': reset_at},
    )

    token = _get_telegram_token(company)
    chat_ids = _get_telegram_chat_ids(company)
    sent = 0
    failed = 0
    if token:
        message = (
            "myTab: eventuali sessioni Telegram rimaste in sospeso sono state azzerate.\n\n"
            "Puoi inviare di nuovo le foto della chiusura "
            "(foglio e report Mooney/LIS/Lotto/Gratta/Sisal, in qualsiasi ordine)."
        )
        for chat_id in chat_ids:
            try:
                if _send_telegram_message(token, chat_id, message):
                    sent += 1
            except Exception:
                failed += 1

    return JsonResponse({
        'status': 'success',
        'data': {
            'reset_at': reset_at,
            'telegram_messages_sent': sent,
            'telegram_messages_failed': failed,
            'known_chats': len(chat_ids),
        },
    })


@require_admin
def api_restart_telegram_bot(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito.'}, status=405)

    company, err = bind_company(request)
    if err:
        return err

    restart_at = timezone.now().isoformat()
    AppSetting.objects.update_or_create(
        company=company,
        key='telegram_bot_restart_requested_at',
        defaults={'value': restart_at},
    )

    return JsonResponse({
        'status': 'success',
        'data': {
            'restart_requested_at': restart_at,
            'message': 'Richiesta di riavvio bot registrata.',
        },
    })


@require_admin
def api_purge_images(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito.'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body or '{}')
        scope = data.get('scope', 'month')
        month = data.get('month', '')

        closure_images = CashClosureImage.objects.filter(closure__company=company)
        draft_images = AcquisitionDraftImage.objects.filter(draft__company=company)

        if scope == 'month':
            if not re.fullmatch(r'\d{4}-\d{2}', month):
                return JsonResponse({'status': 'error', 'error': 'Mese non valido. Usa YYYY-MM.'}, status=400)
            year, month_num = [int(part) for part in month.split('-')]
            closure_images = closure_images.filter(created_at__year=year, created_at__month=month_num)
            draft_images = draft_images.filter(created_at__year=year, created_at__month=month_num)
        elif scope != 'all':
            return JsonResponse({'status': 'error', 'error': 'Ambito eliminazione non valido.'}, status=400)

        closure_count = _delete_image_objects(closure_images)
        draft_ids = list(draft_images.values_list('draft_id', flat=True).distinct())
        draft_count = _delete_image_objects(draft_images)
        if draft_ids:
            AcquisitionDraft.objects.filter(id__in=draft_ids, status='pending').update(
                status='cancelled',
                completed_at=timezone.now(),
            )

        return JsonResponse({
            'status': 'success',
            'data': {
                'closure_images_deleted': closure_count,
                'draft_images_deleted': draft_count,
                'total_deleted': closure_count + draft_count,
            },
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_purge_company_data(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito.'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body or '{}')
        confirm_name = str(data.get('confirm_company_name', '')).strip()
        if confirm_name.lower() != (company.denominazione or '').strip().lower():
            return JsonResponse({
                'status': 'error',
                'error': f'Conferma non valida. Inserisci esattamente "{company.denominazione}".',
            }, status=400)

        closure_images = CashClosureImage.objects.filter(closure__company=company)
        draft_images = AcquisitionDraftImage.objects.filter(draft__company=company)
        deleted_closure_images = _delete_image_objects(closure_images)
        deleted_draft_images = _delete_image_objects(draft_images)

        stats = {
            'closures_deleted': CashClosure.objects.filter(company=company).count(),
            'drafts_deleted': AcquisitionDraft.objects.filter(company=company).count(),
            'departments_deleted': Department.objects.filter(company=company).count(),
            'versamenti_deleted': Versamento.objects.filter(company=company).count(),
            'movimenti_deleted': MovimentoCassa.objects.filter(company=company).count(),
            'fondo_movimenti_deleted': FondoCassaMovimento.objects.filter(company=company).count(),
            'bank_transactions_deleted': BankTransaction.objects.filter(company=company).count(),
            'settings_deleted': AppSetting.objects.filter(company=company).count(),
            'closure_images_deleted': deleted_closure_images,
            'draft_images_deleted': deleted_draft_images,
        }

        with transaction.atomic():
            CashClosure.objects.filter(company=company).delete()
            AcquisitionDraft.objects.filter(company=company).delete()
            Department.objects.filter(company=company).delete()
            Versamento.objects.filter(company=company).delete()
            MovimentoCassa.objects.filter(company=company).delete()
            FondoCassaMovimento.objects.filter(company=company).delete()
            BankTransaction.objects.filter(company=company).delete()
            AppSetting.objects.filter(company=company).delete()

        return JsonResponse({
            'status': 'success',
            'data': {
                'company_id': company.id,
                'company_name': company.denominazione,
                **stats,
            },
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ── ACQUISIZIONE IA (Groq — Llama 4 Scout Vision) ────────────────────────────

MAIN_CLOSURE_AI_PROMPT = """Sei un assistente per la gestione di una tabaccheria italiana.
Analizza queste immagini del RIEPILOGO CHIUSURA CASSA (POS) ed estrai i dati.

Restituisci SOLO un oggetto JSON valido (nessun markdown, nessun backtick, nessun testo aggiuntivo) con questa struttura esatta:

{
  "date": "YYYY-MM-DD",
  "summary": {
    "contanti": 0.00,
    "pag_pos": 0.00,
    "cassa_auto": 0.00,
    "reso_cont": 0.00,
    "reso_auto": 0.00,
    "distrib": 0.00,
    "totale": 0.00
  },
  "items": [
    {"descrizione": "NOME REPARTO", "entrate": 0.00, "uscite": 0.00, "saldo": 0.00}
  ]
}

Regole:
- DATA (obbligatoria se visibile): leggi SOLO dal titolo
  "Riepilogo Chiusure di Cassa del DD/MM/YYYY" (es. del 20/10/2026 → "2026-10-20").
  In alternativa la colonna Data della tabella (stesso giorno). Formato JSON: YYYY-MM-DD.
  VIETATO inventare la data odierna; VIETATO usare date di stampa di altri documenti
  (Mooney, LIS, Contabile Lotto, Sisal). Se non leggibile: "".
- Tutti gli importi sono numeri float (non stringhe).
- "entrate" e "uscite" devono essere sempre importi positivi o 0. Non mettere mai il segno meno nella colonna "uscite".
- saldo = entrate - uscite (PUÒ ESSERE NEGATIVO: normale per Sisal, Lottomatica, Gratta e Vinci se uscite > entrate).
- Nomi reparto in MAIUSCOLO.
- Queste immagini sono SOLO il foglio riepilogo cassa (non i report Lottomatica/Sisal/Gratta separati).
- Per LOTTOMATICA: i valori del riepilogo cassa (NUOVA SEZIONE) sono solo fallback.
  La fonte ufficiale è la foto "Contabile Giornaliero" (Entrate Gioco / Uscite Gioco), che sovrascrive sempre.
- Per SISAL: i valori del riepilogo cassa sono solo fallback.
  La fonte ufficiale è la foto Borderò "MOVIMENTO CONTANTI" (Vendite / Pagamenti del TOTALE), che sovrascrive sempre.
- Per MOONEY: includi SEMPRE le Entrate/Uscite lette dal riepilogo (non azzerarle).
  Il report dedicato le sovrascrive dopo, se disponibile.
- Per GRATTA E VINCI: includi sempre la riga con le Entrate del riepilogo (colonna Entrate); le Uscite
  verranno dal report premi separato quando disponibile.
- Unisci le righe reparto visibili senza duplicarle.
- Includi in "items" TUTTE le righe della tabella reparti con descrizione e importi (anche solo entrate o solo uscite).
  Non omettere nessun reparto: Tabacchi, Caffè, Pasticceria, Bibite, Rosticceria, Pastigliaggi, Cartine,
  Valori bollati, Sigarette elettroniche, Gratta e Vinci, Pag fornitori, Altre uscite, Lottomatica, Mooney, Sisal, ecc.
- Includi anche la sezione "NUOVA SEZIONE GESTORI DI GIOCHI E SERVIZI" (Lottomatica, Mooney, Sisal).
- NON usare la colonna "Reparto" come filtro: il codice reparto può mancare. Righe come
  "VECCHIA GESTIONE GESTORI DI GIOCHI E SERVIZI" e "SISAL" vanno incluse se hanno importi.
- Includi anche righe con uscite e saldo negativo, ad esempio "ALTRE USCITE".
- Escludi solo intestazioni, righe vuote, note, piè pagina e il riepilogo finale con Contanti/Pag.Pos/Cassa Auto/Resi/Distrib./TOTALE.
- Mappa le colonne del summary: contanti→Contanti, pag_pos→Pag.Pos, cassa_auto→Cassa Auto,
  reso_cont→Reso Cont., reso_auto→Reso Auto, distrib→Distrib., totale→TOTALE.
- "totale" è SEMPRE l'ultima colonna della riga riepilogo in fondo (etichetta TOTALE), mai Pag.Pos,
  mai Contanti, mai il totale scassettato, mai la somma parziale di un reparto.
- La riga riepilogo ha 7 valori: Contanti, Pag.Pos, Cassa Auto, Reso Cont., Reso Auto, Distrib., TOTALE.
- Se un valore non è leggibile usa 0.00."""

# Retrocompatibilità
AI_PROMPT = MAIN_CLOSURE_AI_PROMPT


def _json_from_ai_text(raw_json):
    raw_json = (raw_json or '').strip()
    if raw_json.startswith('```'):
        raw_json = raw_json.split('```')[1]
        if raw_json.startswith('json'):
            raw_json = raw_json[4:]
    start = raw_json.find('{')
    end = raw_json.rfind('}')
    if start != -1 and end != -1 and end > start:
        raw_json = raw_json[start:end + 1]
    return json.loads(raw_json)


def _amounts_close(a, b, tol=Decimal('1.00')):
    return abs(_money(a) - _money(b)) <= tol


def _normalize_closure_date(raw) -> str:
    """Normalizza la data del foglio incasso in YYYY-MM-DD (accetta anche DD/MM/YYYY)."""
    if raw is None:
        return ''
    if hasattr(raw, 'isoformat') and not isinstance(raw, str):
        try:
            return raw.isoformat()[:10]
        except Exception:
            return ''
    text = str(raw).strip()
    if not text:
        return ''

    iso = re.search(r'(20\d{2})-(\d{2})-(\d{2})', text)
    if iso:
        try:
            return date_cls(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))).isoformat()
        except ValueError:
            pass

    # Formato italiano DD/MM/YYYY o DD-MM-YYYY (anche dentro una frase)
    it = re.search(r'(\d{1,2})[./-](\d{1,2})[./-](20\d{2})', text)
    if it:
        day, month, year = int(it.group(1)), int(it.group(2)), int(it.group(3))
        try:
            return date_cls(year, month, day).isoformat()
        except ValueError:
            pass

    parsed = parse_date(text[:10])
    return parsed.isoformat() if parsed else ''


def _saldo_reparti(items):
    return sum(
        (_money(it.get('entrate')) - _money(it.get('uscite')) for it in (items or [])),
        MONEY_ZERO,
    )


def _reconcile_totale_cassa(summary, items, pag_pos_override=None):
    """Corregge errori IA frequenti: totale=0, totale=Pag.Pos o totale=Contanti.

    Sul foglio POS la colonna TOTALE è la somma saldi reparti, NON Contanti+Pag.Pos+…
    (es. Contanti 3072 + Pag.Pos 637 ≠ TOTALE 9892).
    """
    summary = summary or {}
    totale = _money(summary.get('totale'))
    contanti = _money(summary.get('contanti'))
    pag_pos = _money(pag_pos_override if pag_pos_override is not None else summary.get('pag_pos'))
    cassa_auto = _money(summary.get('cassa_auto'))
    reso_cont = _money(summary.get('reso_cont'))
    reso_auto = _money(summary.get('reso_auto'))
    distrib = _money(summary.get('distrib'))

    footer_sum = contanti + pag_pos + cassa_auto + reso_cont + reso_auto + distrib
    saldo_reparti = _saldo_reparti(items)

    if totale <= 0:
        # Preferisci somma saldi; Contanti+Pag.Pos non è il TOTALE di cassa
        if saldo_reparti > 0:
            return saldo_reparti
        return footer_sum if footer_sum > 0 else MONEY_ZERO

    # Totale scambiato con Pag.Pos o Contanti
    if saldo_reparti > totale + Decimal('1') and (
        _amounts_close(totale, pag_pos) or _amounts_close(totale, contanti)
    ):
        return saldo_reparti

    # Totale scambiato con la somma metodi di pagamento (Contanti+POS+…)
    if (
        saldo_reparti > totale + Decimal('5')
        and footer_sum > 0
        and _amounts_close(totale, footer_sum)
        and not _amounts_close(saldo_reparti, footer_sum)
    ):
        return saldo_reparti

    # Totale troppo basso rispetto ai reparti e uguale a un pezzo del footer
    if saldo_reparti > totale + Decimal('5') and _amounts_close(saldo_reparti, footer_sum):
        return saldo_reparti

    return totale


def _closure_uses_report_differenza(totale_cassetto, totale, differenza, items):
    """Chiusure acquisite con report giochi: differenza = totale − saldi reparti."""
    if _money(totale_cassetto) > 0:
        return False
    totale = _money(totale)
    if totale <= 0 or not items:
        return False
    saldo_reparti = _saldo_reparti(items)
    return abs(_money(differenza) - (totale - saldo_reparti)) <= Decimal('2.01')


def _calc_closure_differenza(totale, pag_pos, distrib, reso_auto, reso_cont, items, with_reports, totale_scassettato=None):
    if with_reports:
        return _money(totale - _saldo_reparti(items)), MONEY_ZERO
    cassetto = _money(totale_scassettato) if totale_scassettato is not None else MONEY_ZERO
    atteso = totale - pag_pos - distrib - reso_auto - reso_cont
    differenza = _money(cassetto - atteso) if totale_scassettato is not None else MONEY_ZERO
    return differenza, cassetto


def _recalc_closure_differenza_for_update(closure, items_payload, with_reports=None):
    """Ricalcola differenza (e coerenza cassetto) dopo modifica riepilogo/reparti."""
    items_for_calc = []
    for item_data in items_payload or []:
        entrate = _money(item_data.get('entrate', 0))
        uscite = abs(_money(item_data.get('uscite', 0)))
        items_for_calc.append({'entrate': float(entrate), 'uscite': float(uscite)})
    if not items_for_calc:
        for item in closure.items.all():
            items_for_calc.append({
                'entrate': float(item.incomes),
                'uscite': float(item.expenses),
            })

    if with_reports is None:
        with_reports = _closure_uses_report_differenza(
            closure.totale_cassetto,
            closure.totale_generale,
            closure.differenza,
            items_for_calc,
        )
    else:
        with_reports = bool(with_reports)
    totale_scassettato = None if with_reports else closure.totale_cassetto
    differenza, _cassetto = _calc_closure_differenza(
        closure.totale_generale,
        closure.pag_pos,
        closure.distrib,
        closure.reso_auto,
        closure.reso_cont,
        items_for_calc,
        with_reports,
        totale_scassettato,
    )
    return differenza


def _refresh_draft_extract_payload(draft, payload):
    """Ricalcola totale/differenza su payload memorizzato (fix anche bozze già in cache)."""
    payload = copy.deepcopy(payload)
    items = payload.get('items', [])
    summary = payload.get('summary', {})
    with_reports = bool(payload.get('with_reports'))
    totale_from_saldi = bool(payload.get('totale_from_saldi'))
    pag_pos_override = None
    if draft.pag_pos_reale and float(draft.pag_pos_reale) > 0:
        pag_pos_override = float(draft.pag_pos_reale)

    if totale_from_saldi:
        totale = _saldo_reparti(items)
    else:
        totale = _reconcile_totale_cassa(summary, items, pag_pos_override=pag_pos_override)
    pag_pos = _money(pag_pos_override) if pag_pos_override is not None else _money(summary.get('pag_pos'))
    distrib = _money(summary.get('distrib'))
    reso_auto = _money(summary.get('reso_auto'))
    reso_cont = _money(summary.get('reso_cont'))
    differenza, cassetto = _calc_closure_differenza(
        totale, pag_pos, distrib, reso_auto, reso_cont, items, with_reports, draft.totale_scassettato,
    )
    payload['summary'] = {
        **summary,
        'contanti': _money_number(summary.get('contanti')),
        'pag_pos': float(pag_pos),
        'cassa_auto': _money_number(summary.get('cassa_auto')),
        'reso_cont': float(reso_cont),
        'reso_auto': float(reso_auto),
        'distrib': float(distrib),
        'totale': float(totale),
        'totale_cassetto': float(cassetto),
        'differenza': float(differenza),
    }
    payload['totale_from_saldi'] = totale_from_saldi
    return payload


def _parse_ai_closure_payload(
    parsed,
    company,
    totale_scassettato=None,
    draft_id=None,
    operator='IA',
    report_overlays=None,
    with_reports=False,
    pag_pos_override=None,
):
    items = []
    for item in parsed.get('items', []):
        entrate = _money(item.get('entrate'))
        uscite = abs(_money(item.get('uscite')))
        items.append({
            'descrizione': _dept_name(item.get('descrizione', '')),
            'entrate': float(entrate),
            'uscite': float(uscite),
            'saldo': float(_money(entrate - uscite)),
        })

    known = list(Department.objects.filter(company=company).values_list('name', flat=True))
    for item in items:
        resolved = _resolve_dept(item['descrizione'], known)
        if resolved:
            item['descrizione'] = resolved
        else:
            item['descrizione'] = _dept_name(item['descrizione'])

    seen: dict = {}
    for item in items:
        name = item['descrizione']
        if not name or name == 'REPARTO SCONOSCIUTO':
            continue
        if name not in seen:
            seen[name] = item
        else:
            prev = seen[name]
            prev_score = prev['entrate'] + prev['uscite']
            new_score = item['entrate'] + item['uscite']
            if new_score > prev_score:
                seen[name] = item
    items = list(seen.values())

    if report_overlays:
        from .ai_acquisition import merge_report_overlays_into_items
        items = merge_report_overlays_into_items(items, report_overlays)

    summary = parsed.get('summary', {})
    if pag_pos_override is not None:
        pag_pos = _money(pag_pos_override)
    else:
        pag_pos = _money(summary.get('pag_pos'))
    distrib = _money(summary.get('distrib'))
    reso_auto = _money(summary.get('reso_auto'))
    reso_cont = _money(summary.get('reso_cont'))
    # Protocollo Tabaccheria: Totale riportato da cassa = somma algebrica saldi
    totale_from_saldi = bool(parsed.get('totale_from_saldi'))
    if totale_from_saldi:
        totale = _saldo_reparti(items)
    else:
        totale = _reconcile_totale_cassa(summary, items, pag_pos_override=pag_pos_override)
    differenza, cassetto = _calc_closure_differenza(
        totale, pag_pos, distrib, reso_auto, reso_cont, items, with_reports, totale_scassettato,
    )
    if not with_reports and totale_scassettato is None:
        from_summary = summary.get('totale_cassetto', summary.get('totale_scassettato'))
        if from_summary not in (None, '') and _money(from_summary) > 0:
            cassetto = _money(from_summary)
            atteso = totale - pag_pos - distrib - reso_auto - reso_cont
            differenza = _money(cassetto - atteso)

    data = {
        'date': _normalize_closure_date(parsed.get('date', '')),
        'operator': operator,
        'with_reports': bool(with_reports),
        'totale_from_saldi': totale_from_saldi,
        'summary': {
            'contanti': _money_number(summary.get('contanti')),
            'pag_pos': float(pag_pos),
            'cassa_auto': _money_number(summary.get('cassa_auto')),
            'reso_cont': float(reso_cont),
            'reso_auto': float(reso_auto),
            'distrib': float(distrib),
            'totale': float(totale),
            'totale_cassetto': float(cassetto),
            'differenza': float(differenza),
        },
        'items': items,
    }
    if draft_id:
        data['draft_id'] = draft_id
    return data


def _is_json_validate_error(exc):
    msg = str(exc).lower()
    return (
        'json_validate_failed' in msg
        or 'failed to validate json' in msg
        or 'failed_generation' in msg
    )


def _is_model_unavailable_error(exc):
    """Modello ritirato / non accessibile sulla chiave (es. 404 model_not_found)."""
    msg = str(exc or '').lower()
    return (
        'model_not_found' in msg
        or 'does not exist or you do not have access' in msg
        or 'model_decommissioned' in msg
    )


def _extract_ai_with_groq(images, company=None, prompt=None, *, fast=False):
    api_key = _get_groq_key()
    if not api_key:
        raise ValueError('Chiave API Groq non configurata. Chiedi all\'amministratore di inserirla in Impostazioni.')

    from openai import OpenAI

    text_prompt = prompt or MAIN_CLOSURE_AI_PROMPT
    if fast:
        # Classificazione / report dedicati: una sola compressione, output corto.
        shrink_steps = ((720, 55),)
        max_out_tokens = 800
    else:
        # Free tier ~8000 TPM: immagini ridotte.
        shrink_steps = (
            (1100, 70) if len(images) <= 1 else (800, 55),
            (900, 55),
            (640, 40),
        )
        max_out_tokens = 2500
    # Qwen 3.6 ritirato su Groq; default aggiornato a 3.8 (vision + JSON).
    model = (os.environ.get('GROQ_VISION_MODEL') or 'qwen/qwen3.8-27b').strip()
    client = OpenAI(api_key=api_key, base_url='https://api.groq.com/openai/v1')
    last_exc = None

    # Qwen 3.x: con JSON mode il reasoning deve essere spento, altrimenti failed_generation vuoto.
    request_variants = (
        {
            'response_format': {'type': 'json_object'},
            'extra_body': {'reasoning_effort': 'none', 'reasoning_format': 'hidden'},
        },
        {
            'extra_body': {'reasoning_effort': 'none', 'reasoning_format': 'hidden'},
        },
    )

    for attempt, (max_side, quality) in enumerate(shrink_steps):
        payload_images = _shrink_images_for_groq(images, max_side=max_side, quality=quality)
        content = [
            {
                'type': 'image_url',
                'image_url': {'url': f"data:{image['mime']};base64,{image['b64']}"},
            }
            for image in payload_images
        ]
        content.append({'type': 'text', 'text': text_prompt})

        retry_smaller = False
        for variant in request_variants:
            try:
                response = client.chat.completions.create(
                    model=model,
                    temperature=0,
                    max_tokens=max_out_tokens,
                    messages=[{'role': 'user', 'content': content}],
                    **variant,
                )
                raw = (response.choices[0].message.content or '').strip()
                if not raw:
                    raise ValueError('Risposta IA vuota.')
                return _json_from_ai_text(raw)
            except Exception as exc:
                last_exc = exc
                if _is_json_validate_error(exc) or isinstance(exc, (ValueError, json.JSONDecodeError)):
                    # Prova variante successiva, poi eventuale shrink.
                    continue
                if _is_request_too_large_error(exc) and attempt < len(shrink_steps) - 1:
                    retry_smaller = True
                    break
                if _is_rate_limit_error(exc) and attempt < len(shrink_steps) - 1:
                    time.sleep(1.5 * (attempt + 1))
                    retry_smaller = True
                    break
                raise

        if retry_smaller:
            continue
        if attempt < len(shrink_steps) - 1 and last_exc is not None:
            # JSON vuoto/invalido: ritenta con foto più piccola.
            if _is_json_validate_error(last_exc) or isinstance(last_exc, (ValueError, json.JSONDecodeError)):
                continue
        if last_exc is not None:
            raise last_exc

    raise last_exc


def _gemini_vision_model_candidates(*, fast=False, unified=False):
    """Modello stabile prima (meno 503), poi quelli più nuovi."""
    preferred = (os.environ.get('GEMINI_VISION_MODEL') or '').strip()
    # 2.5-flash: più stabile su free tier; 3.5 spesso in high-demand
    defaults = (
        'gemini-2.5-flash',
        'gemini-flash-latest',
        'gemini-3.5-flash',
        'gemini-3.1-flash-lite',
    )
    if preferred:
        ordered_src = (preferred,) + defaults
    else:
        ordered_src = defaults
    seen = set()
    ordered = []
    for name in ordered_src:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    # Unified: fino a 3 modelli; classify fast: 2
    return ordered[:3] if unified else ordered[:2]


def _extract_ai_with_gemini(
    images,
    company=None,
    prompt=None,
    *,
    fast=False,
    expect_xml=False,
    unified=False,
):
    """Chiamata Gemini con backoff su 503 e modello stabile."""
    api_key = _get_gemini_key()
    if not api_key:
        raise ValueError('Chiave API Gemini non configurata. Chiedi all\'amministratore di inserirla in Impostazioni.')

    text_prompt = prompt or MAIN_CLOSURE_AI_PROMPT
    if unified:
        # Una sola chiamata multi-foto: qualità alta, timeout lungo
        shrink_steps = (
            (1600, 80),
            (1280, 72),
            (1024, 65),
        )
        max_out_tokens = 8192
        http_timeout = 120
    elif fast:
        shrink_steps = ((900, 60), (720, 55))
        max_out_tokens = 800
        http_timeout = 45
    else:
        shrink_steps = (
            (1400, 78) if len(images) <= 1 else (1200, 72),
            (1024, 65),
            (800, 55),
        )
        max_out_tokens = 4096
        http_timeout = 70

    models = _gemini_vision_model_candidates(fast=fast, unified=unified)
    last_exc = None
    tried = []
    saw_overload = False
    # Backoff esponenziale consigliato da Google per 503
    overload_delays = (2.0, 4.0, 8.0, 16.0)

    for step_idx, (max_side, quality) in enumerate(shrink_steps):
        payload_images = _shrink_images_for_ai(images, max_side=max_side, quality=quality)
        parts = []
        for image in payload_images:
            parts.append({
                'inline_data': {
                    'mime_type': image['mime'],
                    'data': image['b64'],
                },
            })
        parts.append({'text': text_prompt})
        generation_config = {
            'temperature': 0,
            'maxOutputTokens': max_out_tokens,
        }
        if not expect_xml:
            generation_config['response_mime_type'] = 'application/json'
        payload = {
            'contents': [{'role': 'user', 'parts': parts}],
            'generationConfig': generation_config,
        }
        data = json.dumps(payload).encode('utf-8')

        for model in models:
            if model not in tried:
                tried.append(model)
            url = (
                f'https://generativelanguage.googleapis.com/v1beta/models/'
                f'{urllib.parse.quote(model, safe="")}:generateContent'
                f'?key={urllib.parse.quote(api_key)}'
            )
            for attempt, delay in enumerate(overload_delays):
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                try:
                    with urllib.request.urlopen(req, timeout=http_timeout) as response:
                        result = json.loads(response.read().decode('utf-8'))
                    candidates = result.get('candidates') or []
                    if not candidates:
                        raise ValueError(f'Risposta Gemini senza candidates: {str(result)[:300]}')
                    parts_out = (candidates[0].get('content') or {}).get('parts') or []
                    raw_text = ''
                    for part in parts_out:
                        if isinstance(part, dict) and part.get('text'):
                            raw_text += part['text']
                    raw_text = raw_text.strip()
                    if not raw_text:
                        raise ValueError('Risposta Gemini vuota.')
                    if expect_xml:
                        return raw_text
                    return _json_from_ai_text(raw_text)
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    body = ''
                    try:
                        body = exc.read().decode('utf-8', errors='replace')[:400]
                    except Exception:
                        body = ''
                    if exc.code == 404:
                        break  # modello successivo
                    if exc.code in {429, 503}:
                        saw_overload = True
                        if attempt < len(overload_delays) - 1:
                            time.sleep(delay)
                            continue
                        break  # prossimo modello
                    detail = f' ({body})' if body else ''
                    raise ValueError(f'Errore Gemini HTTP {exc.code}{detail}') from exc
                except Exception as exc:
                    last_exc = exc
                    if _is_timeout_error(exc):
                        break  # riduci immagini
                    if _is_rate_limit_error(exc):
                        saw_overload = True
                        if attempt < len(overload_delays) - 1:
                            time.sleep(delay)
                            continue
                        break
                    if isinstance(exc, (ValueError, json.JSONDecodeError)):
                        break
                    raise
            else:
                continue
            # esci dal loop modelli se timeout → shrink
            if last_exc and _is_timeout_error(last_exc):
                break
        if last_exc and _is_timeout_error(last_exc) and step_idx < len(shrink_steps) - 1:
            continue
        if saw_overload and step_idx < len(shrink_steps) - 1:
            # Dopo aver esaurito backoff+modelli, ritenta payload più piccolo
            saw_overload = False
            continue
        break

    if saw_overload:
        _mark_gemini_cooldown(60)
        raise ValueError(
            'Gemini è momentaneamente sovraccarico dopo diversi tentativi (backoff). '
            f'Modelli provati: {", ".join(tried)}. Riprova tra uno o due minuti.'
        ) from last_exc

    if last_exc and _is_timeout_error(last_exc):
        raise ValueError(
            'Timeout verso Gemini. Riprova con foto meno pesanti o più tardi.'
        ) from last_exc

    raise ValueError(
        'Nessun modello Gemini disponibile per questa chiave API '
        f'(provati: {", ".join(tried)}). '
        'Imposta GEMINI_VISION_MODEL=gemini-2.5-flash nel .env del server.'
    ) from last_exc


def _extract_ai_json(images, company, provider, prompt, *, fast=False, allow_failover=True):
    """Chiama il provider. Failover Groq↔Gemini solo se l'altro ha chiave (non per unified)."""
    preferred = provider or 'gemini'
    chosen = _session_provider(_effective_ai_provider(preferred))

    try:
        if chosen == 'gemini':
            return _extract_ai_with_gemini(images, company, prompt=prompt, fast=fast)
        return _extract_ai_with_groq(images, company, prompt=prompt, fast=fast)
    except Exception as exc:
        if not allow_failover:
            raise
        # Unified Gemini path disabilita failover; qui solo per chiamate legacy
        alt = _failover_provider(chosen)
        if not alt:
            raise
        if chosen == 'gemini' and _is_capacity_error(exc, 'gemini'):
            # Non forzare Groq se l'utente vuole Gemini: riprova solo se Groq è l'unica via
            if preferred == 'gemini':
                raise
            _mark_gemini_cooldown(60)
            _force_session_provider(alt, note=f'{chosen}_overload→{alt}')
            return _extract_ai_json(
                images, company, alt, prompt, fast=fast, allow_failover=False,
            )
        if chosen == 'groq' and _is_capacity_error(exc, 'groq'):
            _force_session_provider(alt, note=f'{chosen}_tpm→{alt}')
            return _extract_ai_json(
                images, company, alt, prompt, fast=fast, allow_failover=False,
            )
        if chosen == 'groq' and _is_model_unavailable_error(exc):
            _force_session_provider(alt, note=f'{chosen}_model→{alt}')
            return _extract_ai_json(
                images, company, alt, prompt, fast=fast, allow_failover=False,
            )
        raise


def _extract_gemini_unified_bundle(images, company):
    """Una sola chiamata Gemini multi-foto → XML → parsing locale."""
    from .ai_acquisition import (
        UNIFIED_ACQUISITION_XML_PROMPT,
        build_unified_image_roles,
        parse_unified_acquisition_xml,
    )

    roles = build_unified_image_roles(len(images))
    role_lines = []
    for i, role in enumerate(roles, start=1):
        role_lines.append(f'- IMG_{i}: ruolo atteso = {role}')
    prompt = (
        UNIFIED_ACQUISITION_XML_PROMPT
        + '\n\nOrdine foto in questa richiesta:\n'
        + '\n'.join(role_lines)
        + '\nLe immagini seguono esattamente questo ordine (IMG_1 prima, poi IMG_2, …).'
    )
    raw_xml = _extract_ai_with_gemini(
        images,
        company,
        prompt=prompt,
        expect_xml=True,
        unified=True,
    )
    bundle = parse_unified_acquisition_xml(raw_xml)
    overlays = bundle.pop('overlays', {}) or {}
    parsed = {
        'date': _normalize_closure_date(bundle.get('date') or ''),
        'summary': bundle.get('summary') or {},
        'items': bundle.get('items') or [],
        'image_types': roles,
        'slot_strategy': 'unified_xml',
    }
    return parsed, overlays


def _extract_report_overlays(report_slots, company, provider):
    from .ai_acquisition import REPORT_PROMPTS, normalize_report_overlay

    def _one(key, image):
        close_old_connections()
        prompt = REPORT_PROMPTS.get(key)
        if not prompt or not image:
            return key, None, None
        last_exc = None
        # Stessi prompt di Groq; fast=False = profilo OCR (1100px come Groq)
        for attempt in range(2):
            try:
                parsed = _extract_ai_json([image], company, provider, prompt, fast=False)
                return key, normalize_report_overlay(key, parsed), None
            except Exception as exc:
                last_exc = exc
                if _is_timeout_error(exc) or _is_rate_limit_error(exc) or '503' in str(exc):
                    time.sleep(1.0 * (attempt + 1))
                    continue
                break
        return key, None, last_exc

    overlays = {}
    items = [(k, img) for k, img in report_slots.items() if k and img]
    if not items:
        return overlays

    # Gemini: sequenziale (meno 429, overlay più completi). Groq: parallelo.
    if provider == 'gemini':
        for key, image in items:
            key, normalized, err = _one(key, image)
            if normalized:
                overlays[key] = normalized
            elif err and key in ('lottomatica', 'sisal', 'mooney', 'gratta', 'lis'):
                overlays.setdefault('_errors', {})[key] = str(err)[:200]
        close_old_connections()
        return overlays

    with ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        futures = [pool.submit(_one, key, image) for key, image in items]
        for fut in as_completed(futures):
            key, normalized, err = fut.result()
            if normalized:
                overlays[key] = normalized
            elif err and key in ('lottomatica', 'sisal', 'mooney', 'gratta', 'lis'):
                overlays.setdefault('_errors', {})[key] = str(err)[:200]
    close_old_connections()
    return overlays


def _expected_report_keys(image_count):
    from .ai_acquisition import REPORT_SLOT_ORDER
    # 6 file: Lottomatica, Mooney, Gratta, Sisal (stesso ordine del fallback posizionale)
    if int(image_count or 0) >= 6:
        return ['lottomatica', 'mooney', 'gratta', 'sisal']
    return list(REPORT_SLOT_ORDER)


def _fill_missing_report_slots_safe(images, image_types, report_slots, footer_images, company, provider):
    """Completa gli slot report senza rubare foto di riepilogo cassa/footer.

    1) Usa tipi già classificati (lottomatica/mooney/…).
    2) Riclassifica in parallelo solo le foto `other`.
    3) Posizionale totale solo se non c'è nessun report riconosciuto.
    """
    from .ai_acquisition import split_acquisition_images_by_position

    expected = _expected_report_keys(len(images))
    types = list(image_types) if image_types and len(image_types) == len(images) else ['other'] * len(images)
    used = {id(img) for img in report_slots.values()}
    used.update(id(img) for img in (footer_images or []))

    # 1) Tipi già corretti ma non ancora in slots
    for idx, img in enumerate(images):
        t = types[idx]
        if t in expected and t not in report_slots and id(img) not in used:
            report_slots[t] = img
            used.add(id(img))

    missing = [key for key in expected if key not in report_slots]
    if not missing:
        return report_slots, types

    # 2) Solo foto non-main/non-footer: riclassifica le `other`
    other_idxs = [
        i for i, img in enumerate(images)
        if id(img) not in used and types[i] not in {'main_closure', 'summary_footer', *expected}
    ]
    if other_idxs and missing:
        def _reclass(i):
            close_old_connections()
            return i, _classify_acquisition_image(images[i], company, provider)

        with ThreadPoolExecutor(max_workers=min(4, len(other_idxs))) as pool:
            for fut in as_completed([pool.submit(_reclass, i) for i in other_idxs]):
                idx, guessed = fut.result()
                types[idx] = guessed
                if guessed in missing and guessed not in report_slots and id(images[idx]) not in used:
                    report_slots[guessed] = images[idx]
                    used.add(id(images[idx]))
                    missing = [key for key in expected if key not in report_slots]
        close_old_connections()

    missing = [key for key in expected if key not in report_slots]
    if not missing:
        return report_slots, types

    # 3) Fallback posizionale SOLO se nessun report è stato riconosciuto
    if report_slots:
        # Non forzare ordine upload sulle foto rimaste: rischia di mappare Sisal→Lottomatica
        return report_slots, types

    _main_pos, slots_pos, _footer_pos = split_acquisition_images_by_position(images)
    for key, img in slots_pos.items():
        if key in report_slots:
            continue
        # Non assegnare un'immagine già usata come main tipizzata
        try:
            idx = next(i for i, candidate in enumerate(images) if id(candidate) == id(img))
        except StopIteration:
            continue
        if types[idx] in {'main_closure', 'summary_footer'}:
            continue
        report_slots[key] = img
        types[idx] = key

    return report_slots, types


def _classify_acquisition_image(image, company, provider):
    from .ai_acquisition import CLASSIFY_PROMPT, normalize_image_type

    for attempt in range(2):
        try:
            # fast=True → stessa compressione 720px usata da Groq
            parsed = _extract_ai_json([image], company, provider, CLASSIFY_PROMPT, fast=True)
            return normalize_image_type(parsed.get('type'))
        except Exception as exc:
            if _is_timeout_error(exc) or _is_rate_limit_error(exc) or '503' in str(exc):
                time.sleep(1.0 * (attempt + 1))
                continue
            return 'other'
    return 'other'


def _classify_acquisition_images(images, company, provider):
    """Classifica le foto in parallelo (una foto per richiesta, come Groq)."""
    if not images:
        return []
    if len(images) == 1:
        return [_classify_acquisition_image(images[0], company, provider)]

    results = ['other'] * len(images)

    def _one(idx, image):
        close_old_connections()
        return idx, _classify_acquisition_image(image, company, provider)

    # Gemini: meno parallelismo → meno 429
    workers = min(2 if provider == 'gemini' else 4, len(images))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_one, i, img) for i, img in enumerate(images)]
        for fut in as_completed(futures):
            idx, value = fut.result()
            results[idx] = value
    close_old_connections()
    return results


def _item_descrizione(item):
    """Chiave reparto dall'estrazione IA (campo ufficiale: descrizione)."""
    if not isinstance(item, dict):
        return ''
    return str(
        item.get('descrizione')
        or item.get('department')
        or item.get('name')
        or item.get('description')
        or ''
    ).strip()


def _item_has_amounts(item):
    try:
        return abs(float(item.get('entrate') or 0)) > 0 or abs(float(item.get('uscite') or 0)) > 0
    except (TypeError, ValueError):
        return False


def _merge_two_page_parsed(base, extra):
    """Unisce due estrazioni (pagina 1 + pagina 2) per il free tier Groq (1 foto/request)."""
    if not base:
        return extra
    if not extra:
        return base
    out = dict(base)
    base_date = _normalize_closure_date(out.get('date'))
    extra_date = _normalize_closure_date(extra.get('date'))
    out['date'] = base_date or extra_date

    base_sum = dict(out.get('summary') or {})
    for key, value in dict(extra.get('summary') or {}).items():
        current = base_sum.get(key)
        empty_current = current in (None, '', 0, 0.0)
        empty_value = value in (None, '', 0, 0.0)
        if empty_current and not empty_value:
            base_sum[key] = value
    out['summary'] = base_sum

    by_name = {}
    for item in list(out.get('items') or []) + list(extra.get('items') or []):
        name = _item_descrizione(item)
        if not name:
            continue
        key = name.upper()
        existing = by_name.get(key)
        if existing is None:
            by_name[key] = dict(item)
            by_name[key]['descrizione'] = name.upper()
            continue
        # Stesso reparto su entrambe le pagine: tieni i valori non vuoti / più completi.
        for field in ('entrate', 'uscite', 'saldo'):
            cur = existing.get(field)
            nxt = item.get(field)
            empty_cur = cur in (None, '', 0, 0.0)
            empty_nxt = nxt in (None, '', 0, 0.0)
            if empty_cur and not empty_nxt:
                existing[field] = nxt
        if not _item_has_amounts(existing) and _item_has_amounts(item):
            by_name[key] = dict(item)
            by_name[key]['descrizione'] = name.upper()

    out['items'] = list(by_name.values())
    return out


def _extract_main_closure_images(images, company, provider):
    """Estrae il riepilogo cassa; con più foto processa una pagina alla volta (meno timeout)."""
    if not images:
        return {'date': '', 'summary': {}, 'items': []}
    if len(images) > 1:
        merged = None
        for image in images:
            parsed = _extract_ai_json([image], company, provider, MAIN_CLOSURE_AI_PROMPT)
            merged = _merge_two_page_parsed(merged, parsed)
        return merged or {'date': '', 'summary': {}, 'items': []}
    return _extract_ai_json(images, company, provider, MAIN_CLOSURE_AI_PROMPT)


def _extract_closure_two_files(images, company, provider):
    """Protocollo Tabaccheria (fino a 7 file).

    Classifica le foto per contenuto; estrae reparti dal foglio + Contanti/Pag.Pos/TOTALE
    con prompt dedicato al footer (come l'altra azienda); overlay report giochi/LIS.
    Differenza sullo scassettato (with_reports=False).
    """
    from .ai_acquisition import (
        TWO_MODE_REPORT_KEYS,
        merge_five_files_summary,
        split_acquisition_images,
        split_two_mode_images,
        strip_gestori_sheet_items,
    )

    operator_label = 'IA Gemini' if provider == 'gemini' else 'IA Groq'
    image_types = []
    report_slots = {}
    main_images = list(images or [])
    footer_images = []

    if len(images) >= 3:
        try:
            image_types = _classify_acquisition_images(images, company, provider)
            _main, slots, footer_images = split_acquisition_images(images, image_types)
            footer_images = list(footer_images or [])
            report_slots = {
                key: img for key, img in (slots or {}).items()
                if key in TWO_MODE_REPORT_KEYS and img
            }
        except Exception:
            image_types = []
            report_slots = {}
            footer_images = []

        if not report_slots:
            main_images, report_slots = split_two_mode_images(images)
            footer_images = list(main_images)
        else:
            slot_ids = {id(img) for img in report_slots.values()}
            # Reparti: tutto ciò che non è report
            main_images = [img for img in images if id(img) not in slot_ids]
            if not main_images:
                main_images = list(_main or images[:1])
            if not footer_images:
                footer_images = list(main_images)
    else:
        # 1–2 foto: solo foglio; footer = stesse immagini
        footer_images = list(main_images)

    parsed = _extract_main_closure_images(main_images or images, company, provider)

    # Contanti / Pag.Pos / TOTALE: estrazione dedicata (stesso percorso dell'altra azienda)
    footer_sources = footer_images or list(main_images or images or [])
    footer_parsed = _extract_footer_summary(footer_sources, company, provider)
    if footer_parsed:
        parsed = merge_five_files_summary(parsed, footer_parsed)

    overlays = _extract_report_overlays(report_slots, company, provider) if report_slots else {}

    if report_slots:
        parsed['items'] = strip_gestori_sheet_items(parsed.get('items'))

    mooney_overlay = overlays.get('mooney')
    if isinstance(mooney_overlay, dict):
        mooney_overlay['_department'] = 'MOONEY'
    lis_overlay = overlays.get('lis')
    if isinstance(lis_overlay, dict):
        lis_overlay['_department'] = 'LIS'
    sisal_overlay = overlays.get('sisal')
    if isinstance(sisal_overlay, dict):
        sisal_overlay['_department'] = 'SISAL'
    lotto_overlay = overlays.get('lottomatica')
    if isinstance(lotto_overlay, dict):
        lotto_overlay['_department'] = 'LOTTOMATICA'

    parsed['image_types'] = image_types
    keys = {k for k in report_slots if k in TWO_MODE_REPORT_KEYS}
    if image_types and keys:
        parsed['slot_strategy'] = 'two_mode_classify'
    elif keys:
        parsed['slot_strategy'] = 'two_mode_positional_fallback'
    else:
        parsed['slot_strategy'] = 'two_mode'
    # Totale riportato da cassa = somma algebrica saldi (si aggiorna con i reparti)
    parsed['totale_from_saldi'] = True
    return parsed, operator_label, overlays, False


def _extract_footer_summary(images, company, provider):
    from .ai_acquisition import FIVE_FILES_SUMMARY_PROMPT, pick_best_footer_parsed

    if not images:
        return None
    # Prova fino a 2 foto (tipicamente pagina coda + eventuale footer tipizzato)
    sources = list(images[-2:]) if len(images) > 2 else list(images)
    candidates = []
    for image in sources:
        try:
            candidates.append(
                _extract_ai_json(
                    [image],
                    company,
                    provider,
                    FIVE_FILES_SUMMARY_PROMPT,
                    fast=False,  # TOTALE/Contanti/Pag.Pos: OCR accurato
                )
            )
        except Exception:
            continue
    if not candidates:
        return None
    return pick_best_footer_parsed(candidates)


def _extract_closure_five_files(images, company, provider):
    """Protocollo a 5/6 file.

    Gemini: 1 chiamata multi-foto → XML → regole in locale.
    Groq: classificazione + estrazioni dedicate (legacy).
    """
    from .ai_acquisition import (
        merge_five_files_summary,
        split_acquisition_images,
        split_acquisition_images_by_position,
    )

    operator_label = 'IA Gemini' if provider == 'gemini' else 'IA Groq'

    if provider == 'gemini':
        parsed, overlays = _extract_gemini_unified_bundle(images, company)
        has_reports = bool(overlays)
        return parsed, operator_label, overlays, has_reports

    image_types = []
    try:
        image_types = _classify_acquisition_images(images, company, provider)
        main_images, report_slots, footer_images = split_acquisition_images(images, image_types)
    except Exception:
        main_images, report_slots, footer_images = split_acquisition_images_by_position(images)
        image_types = []

    expected = _expected_report_keys(len(images))
    if len(report_slots) < len(expected):
        report_slots, image_types = _fill_missing_report_slots_safe(
            images, image_types, report_slots, footer_images, company, provider,
        )
        main_images, report_slots, footer_images = split_acquisition_images(
            images, image_types if image_types else None,
        )
        report_ids = {id(img) for img in report_slots.values()}
        footer_ids = {id(img) for img in footer_images}
        rebuilt_main = [
            img for img in images
            if id(img) not in report_ids and id(img) not in footer_ids
        ]
        if rebuilt_main:
            main_images = rebuilt_main

    if main_images:
        parsed = _extract_main_closure_images(main_images, company, provider)
    elif report_slots:
        parsed = {'date': '', 'summary': {}, 'items': []}
    else:
        parsed = _extract_main_closure_images(images, company, provider)

    footer_sources = list(footer_images)
    if not footer_sources:
        footer_sources = list(main_images[-1:]) if main_images else []
    footer_parsed = _extract_footer_summary(footer_sources, company, provider)
    if footer_parsed:
        parsed = merge_five_files_summary(parsed, footer_parsed)

    overlays = _extract_report_overlays(report_slots, company, provider) if report_slots else {}
    parsed['image_types'] = image_types
    parsed['slot_strategy'] = 'classify'
    has_reports = bool(report_slots)
    return parsed, operator_label, overlays, has_reports


def _extract_closure_for_company(images, company, provider):
    from .ai_acquisition import (
        AI_ACQUISITION_MODE_TWO,
        get_ai_acquisition_file_mode,
        validate_acquisition_file_count,
    )

    validate_acquisition_file_count(company, len(images))
    if get_ai_acquisition_file_mode(company) == AI_ACQUISITION_MODE_TWO:
        return _extract_closure_two_files(images, company, provider)
    return _extract_closure_five_files(images, company, provider)


def _extract_ai_payload(images, company, provider=None):
    if provider is None:
        provider = _resolve_ai_provider(None, company)
    parsed, operator, _overlays, _has_reports = _extract_closure_for_company(images, company, provider)
    return parsed, operator


def _sort_upload_file_keys(file_keys):
    def order_key(name):
        match = re.search(r'(\d+)', name or '')
        return int(match.group(1)) if match else 0
    return sorted(file_keys, key=order_key)


def _load_draft_images_for_ai(draft, provider):
    images = []
    for draft_image in draft.images.order_by('id'):
        try:
            with draft_image.image.open('rb') as img:
                raw = img.read()
        except FileNotFoundError as exc:
            raise ValueError(
                'Le foto di questa bozza non sono più disponibili sul server. '
                'Aggiorna myTab e fai reinviare le foto all’operatore.'
            ) from exc
        mime, b64, _ = _prepare_ai_image_for_provider(raw, provider)
        images.append({'mime': mime, 'b64': b64})
    if not images:
        raise ValueError('Bozza senza immagini')
    return images


def _run_draft_extract_job(draft_id, user_id=None, force=False):
    """Worker in background: classifica, estrae, salva payload sulla bozza."""
    close_old_connections()
    draft = None
    _reset_ai_session()
    try:
        draft = AcquisitionDraft.objects.select_related('company').prefetch_related('images').get(id=draft_id)
        company = draft.company
        user = None
        if user_id:
            try:
                user = User.objects.get(id=user_id)
            except User.DoesNotExist:
                user = None

        preferred = _resolve_ai_provider(user, company)
        provider = _effective_ai_provider(preferred)

        if provider == 'gemini' and not _get_gemini_key():
            raise ValueError('Chiave API Gemini non configurata.')
        if provider == 'groq' and not _get_groq_key():
            raise ValueError('Chiave API Groq non configurata.')

        draft.extract_job_status = 'processing'
        draft.extract_error = ''
        draft.save(update_fields=['extract_job_status', 'extract_error'])

        images = _load_draft_images_for_ai(draft, provider)
        parsed, operator, report_overlays, has_reports = _extract_closure_for_company(images, company, provider)

        actual = _session_provider(provider)
        failover_note = getattr(_ai_session, 'failover_note', None)
        if failover_note:
            operator = f'IA {actual.capitalize()} (failover)'
        elif actual != preferred:
            operator = f'IA {actual.capitalize()}'

        pag_pos_override = None
        if draft.pag_pos_reale and float(draft.pag_pos_reale) > 0:
            pag_pos_override = float(draft.pag_pos_reale)

        payload = _parse_ai_closure_payload(
            parsed,
            company,
            totale_scassettato=draft.totale_scassettato,
            draft_id=draft.id,
            operator=operator,
            report_overlays=report_overlays,
            with_reports=has_reports,
            pag_pos_override=pag_pos_override,
        )
        if report_overlays:
            applied = [k for k in report_overlays if k != '_errors']
            payload['report_overlays_applied'] = applied
            errors = report_overlays.get('_errors')
            if errors:
                payload['report_overlays_errors'] = errors
        if failover_note:
            payload['provider_failover'] = failover_note
        payload['provider_preferred'] = preferred
        payload['provider_used'] = actual

        draft.extracted_payload = payload
        draft.extracted_provider = actual
        draft.extracted_at = timezone.now()
        draft.extract_job_status = 'ready'
        draft.extract_error = ''
        draft.save(update_fields=[
            'extracted_payload',
            'extracted_provider',
            'extracted_at',
            'extract_job_status',
            'extract_error',
        ])
    except Exception as exc:
        if draft is not None:
            draft.extract_job_status = 'error'
            draft.extract_error = str(exc)
            if _is_rate_limit_error(exc) or _is_capacity_error(exc):
                draft.extract_error = (
                    'Gemini temporaneamente non disponibile dopo i tentativi automatici. '
                    'Attendi 1–2 minuti e riprova l\'estrazione.'
                )
            draft.save(update_fields=['extract_job_status', 'extract_error'])
    finally:
        _reset_ai_session()
        close_old_connections()


def _start_draft_extract_job(draft_id, user_id=None, force=False):
    thread = threading.Thread(
        target=_run_draft_extract_job,
        kwargs={'draft_id': draft_id, 'user_id': user_id, 'force': force},
        daemon=True,
        name=f'draft-extract-{draft_id}',
    )
    thread.start()
    return thread


def _queue_draft_extract(draft, user, *, force=False):
    """Marca la bozza in coda e avvia il worker. Idempotente se già in corso."""
    if not force and draft.extract_job_status in {'queued', 'processing'}:
        return draft.extract_job_status
    if not force and draft.extract_job_status == 'ready' and draft.extracted_payload:
        return 'ready'

    draft.extract_job_status = 'queued'
    draft.extract_error = ''
    if force:
        draft.extracted_payload = None
        draft.extracted_provider = ''
        draft.extracted_at = None
        draft.save(update_fields=[
            'extract_job_status',
            'extract_error',
            'extracted_payload',
            'extracted_provider',
            'extracted_at',
        ])
    else:
        draft.save(update_fields=['extract_job_status', 'extract_error'])

    _start_draft_extract_job(draft.id, user_id=getattr(user, 'id', None), force=force)
    return 'queued'


def _draft_extract_status_payload(draft):
    status = draft.extract_job_status or ''
    body = {
        'draft_id': draft.id,
        'extract_status': status or 'idle',
        'provider': draft.extracted_provider or None,
        'error': draft.extract_error or None,
    }
    if status == 'ready' and draft.extracted_payload:
        payload = _refresh_draft_extract_payload(draft, draft.extracted_payload)
        body['status'] = 'success'
        body['data'] = {
            **payload,
            'images': _draft_extract_images(draft),
            'draft_id': draft.id,
        }
    elif status == 'error':
        body['status'] = 'error'
    else:
        body['status'] = status or 'idle'
    return body


@require_auth
def api_acquisition_ai_provider(request):
    """Modello IA aziendale (GET per tutti; POST solo admin)."""
    company, err = bind_company(request)
    if err:
        return err

    if request.method == 'GET':
        return JsonResponse({'status': 'success', 'data': _ai_provider_options(request.user, company)})

    if request.method == 'POST':
        if not _is_admin(request.user):
            return JsonResponse(
                {'status': 'error', 'error': 'Solo l\'amministratore può cambiare il modello IA.'},
                status=403,
            )
        try:
            data = json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
        provider = str(data.get('ai_acquisition_provider', '')).strip().lower()
        if provider not in {'groq', 'gemini'}:
            return JsonResponse({'status': 'error', 'error': 'Modello non valido'}, status=400)
        try:
            _set_ai_provider(company, provider)
        except ValueError as exc:
            return JsonResponse({'status': 'error', 'error': str(exc)}, status=400)
        return JsonResponse({'status': 'success', 'data': _ai_provider_options(request.user, company)})

    return JsonResponse({'status': 'error', 'error': 'Metodo non consentito'}, status=405)


@require_auth
def api_extract_closure_ai(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Metodo non consentito. Usa POST.'}, status=405)

    company, err = bind_company(request)
    if err:
        return err

    if not request.FILES:
        return JsonResponse({'error': 'Nessuna immagine fornita.'}, status=400)

    try:
        provider = _resolve_ai_provider(request.user, company)
        if provider == 'gemini' and not _get_gemini_key():
            return JsonResponse({'error': 'Chiave API Gemini non configurata. Chiedi all\'amministratore.'}, status=400)
        if provider == 'groq' and not _get_groq_key():
            return JsonResponse({'error': 'Chiave API Groq non configurata. Chiedi all\'amministratore.'}, status=400)

        from .ai_acquisition import validate_acquisition_file_count
        file_keys = _sort_upload_file_keys(request.FILES.keys())
        validate_acquisition_file_count(company, len(file_keys))

        draft = AcquisitionDraft.objects.create(company=company, source='web', operator=request.user.username)
        for file_key in file_keys:
            f = request.FILES[file_key]
            file_bytes = f.read()
            try:
                _mime, _b64, normalized_bytes = _prepare_ai_image_for_provider(file_bytes, provider)
            except ValueError as exc:
                draft.delete()
                return JsonResponse({'status': 'error', 'error': str(exc)}, status=400)
            AcquisitionDraftImage.objects.create(
                draft=draft,
                image=ContentFile(normalized_bytes, name=f'web_{request.user.id}_{draft.id}_{file_key}.jpg'),
            )

        _queue_draft_extract(draft, request.user, force=True)
        return JsonResponse({
            'status': 'queued',
            'extract_status': 'queued',
            'provider': provider,
            'draft_id': draft.id,
            'data': {'draft_id': draft.id},
        })

    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)
    except Exception as e:
        provider = _resolve_ai_provider(request.user, company) if request.user.is_authenticated else _default_ai_provider()
        if _is_rate_limit_error(e):
            return JsonResponse({'error': _rate_limit_message(provider)}, status=429)
        return JsonResponse({'error': f'Errore acquisizione IA: {e}'}, status=500)


# ── BOZZE ACQUISIZIONE TELEGRAM ──────────────────────────────────────────────

# ── WEB PUSH + BOZZE TELEGRAM ────────────────────────────────────────────────

def _user_can_receive_push(user, company):
    if not user.is_authenticated or not company:
        return False
    if is_admin_user(user):
        return user_companies(user).filter(id=company.id).exists()
    assigned = get_user_assigned_company(user)
    return bool(assigned and assigned.id == company.id)


def _user_can_acquire_ai(user, company):
    from .draft_notifications import users_with_acquisisci_access
    return user in users_with_acquisisci_access(company)


@require_auth
def api_push_vapid_public_key(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_receive_push(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    try:
        from .draft_notifications import get_vapid_public_key
        return JsonResponse({'status': 'success', 'data': {'public_key': get_vapid_public_key()}})
    except Exception as exc:
        return JsonResponse({'status': 'error', 'error': f'Push non disponibile: {exc}'}, status=500)


@require_auth
def api_push_subscribe(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_receive_push(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    endpoint = (data.get('endpoint') or '').strip()
    keys = data.get('keys') or {}
    p256dh = (keys.get('p256dh') or '').strip()
    auth = (keys.get('auth') or '').strip()
    if not endpoint or not p256dh or not auth:
        return JsonResponse({'status': 'error', 'error': 'Sottoscrizione push non valida'}, status=400)
    PushSubscription.objects.update_or_create(
        user=request.user,
        endpoint=endpoint,
        defaults={
            'company': company,
            'p256dh': p256dh,
            'auth': auth,
            'user_agent': (request.META.get('HTTP_USER_AGENT') or '')[:255],
        },
    )
    return JsonResponse({'status': 'success'})


@require_auth
def api_push_unsubscribe(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    endpoint = (data.get('endpoint') or '').strip()
    if endpoint:
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    else:
        PushSubscription.objects.filter(user=request.user).delete()
    return JsonResponse({'status': 'success'})


@require_auth
def api_push_status(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_receive_push(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    vapid_configured = False
    vapid_error = ''
    vapid_public_key = ''
    try:
        from .draft_notifications import get_vapid_public_key
        vapid_public_key = get_vapid_public_key()
        vapid_configured = True
    except Exception as exc:
        vapid_error = str(exc)
    current_endpoint = (request.GET.get('endpoint') or '').strip()
    from .draft_notifications import device_label, push_subscriptions_for_company
    subs_qs = push_subscriptions_for_company(company)
    company_devices = subs_qs.count()
    user_devices = subs_qs.filter(user=request.user).count()
    devices = [
        {
            'username': sub.user.get_username(),
            'device': device_label(sub.user_agent),
            'updated_at': sub.updated_at.isoformat(),
            'is_current': bool(current_endpoint and sub.endpoint == current_endpoint),
        }
        for sub in subs_qs.order_by('-updated_at')
    ]
    return JsonResponse({
        'status': 'success',
        'data': {
            'company_devices': company_devices,
            'user_devices': user_devices,
            'devices': devices,
            'vapid_configured': vapid_configured,
            'vapid_error': vapid_error,
            'vapid_public_key': vapid_public_key,
        },
    })


@require_auth
def api_push_test(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_receive_push(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    from .draft_notifications import push_subscriptions_for_company, send_test_push
    company_devices = push_subscriptions_for_company(company).count()
    if company_devices == 0:
        return JsonResponse({
            'status': 'error',
            'error': 'Nessun dispositivo registrato. Registra almeno uno smartphone.',
        }, status=400)
    try:
        push_sent, push_failed, push_removed, push_errors = send_test_push(company)
    except Exception as exc:
        return JsonResponse({'status': 'error', 'error': f'Invio test fallito: {exc}'}, status=500)
    return JsonResponse({
        'status': 'success',
        'data': {
            'push_sent': push_sent,
            'push_failed': push_failed,
            'push_removed': push_removed,
            'company_devices': company_devices,
            'push_errors': push_errors[:3],
        },
    })


@require_auth
def api_push_forward_last_closure(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_receive_push(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    from .draft_notifications import push_subscriptions_for_company, send_last_closure_balances
    company_devices = push_subscriptions_for_company(company).count()
    try:
        result = send_last_closure_balances(company)
    except Exception as exc:
        return JsonResponse({'status': 'error', 'error': f'Inoltro saldi fallito: {exc}'}, status=500)
    if not result.get('ok'):
        return JsonResponse({'status': 'error', 'error': result.get('error', 'Nessuna chiusura registrata.')}, status=404)
    return JsonResponse({
        'status': 'success',
        'data': {
            'closure_id': result.get('closure_id'),
            'push_sent': result.get('push_sent', 0),
            'telegram_sent': result.get('telegram_sent', 0),
            'company_devices': company_devices,
            'confirmation_message': result.get('confirmation_message', ''),
        },
    })


@require_auth
def api_acquisition_drafts_mark_seen(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    if not _user_can_acquire_ai(request.user, company):
        return JsonResponse({'status': 'error', 'error': 'Permesso negato'}, status=403)
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        data = {}
    draft_ids = data.get('draft_ids')
    qs = AcquisitionDraft.objects.filter(company=company, status='pending', source='telegram', viewed_at__isnull=True)
    if draft_ids:
        qs = qs.filter(id__in=[int(i) for i in draft_ids if str(i).isdigit()])
    updated = qs.update(viewed_at=timezone.now())
    return JsonResponse({'status': 'success', 'data': {'marked': updated}})


@require_auth
def api_acquisition_drafts_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    drafts = AcquisitionDraft.objects.filter(company=company, status='pending', source='telegram').prefetch_related('images')[:20]
    return JsonResponse({
        'status': 'success',
        'data': [{
            'id': d.id,
            'source': d.source,
            'operator': d.operator,
            'totale_scassettato': float(d.totale_scassettato),
            'pag_pos_reale': float(d.pag_pos_reale or 0),
            'photo_count': d.images.count(),
            'created_at': d.created_at.isoformat(),
            'viewed': d.viewed_at is not None,
        } for d in drafts],
    })


def _draft_extract_images(draft):
    return [{
        'id': image.id,
        'url': f'/api/acquisition-draft-images/{image.id}/view/',
    } for image in draft.images.all()]


def _draft_extract_json_response(draft, payload, provider, *, cached=False):
    return JsonResponse({
        'status': 'success',
        'provider': provider,
        'cached': cached,
        'extract_status': 'ready',
        'draft_id': draft.id,
        'data': {
            **payload,
            'images': _draft_extract_images(draft),
            'draft_id': draft.id,
        },
    })


@require_auth
def api_acquisition_draft_extract_status(request, draft_id):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company, err = bind_company(request)
        if err:
            return err
        draft = AcquisitionDraft.objects.prefetch_related('images').get(id=draft_id, company=company)
    except AcquisitionDraft.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Bozza non trovata'}, status=404)

    draft.refresh_from_db()
    body = _draft_extract_status_payload(draft)
    if body.get('extract_status') == 'error':
        return JsonResponse({
            'status': 'error',
            'extract_status': 'error',
            'draft_id': draft.id,
            'error': draft.extract_error or 'Errore durante l\'estrazione IA.',
            'provider': draft.extracted_provider or None,
        }, status=400)
    return JsonResponse(body)


@require_auth
def api_acquisition_draft_extract(request, draft_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company, err = bind_company(request)
        if err:
            return err
        draft = AcquisitionDraft.objects.prefetch_related('images').get(id=draft_id, company=company, status='pending')
    except AcquisitionDraft.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Bozza non trovata'}, status=404)

    if draft.viewed_at is None:
        draft.viewed_at = timezone.now()
        draft.save(update_fields=['viewed_at'])

    force = False
    if request.body:
        try:
            body = json.loads(request.body.decode('utf-8'))
            force = bool(body.get('force'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass

    if draft.extracted_payload and draft.extract_job_status == 'ready' and not force:
        provider = draft.extracted_provider or _resolve_ai_provider(request.user, company)
        old_totale = (draft.extracted_payload.get('summary') or {}).get('totale')
        payload = _refresh_draft_extract_payload(draft, draft.extracted_payload)
        if (payload.get('summary') or {}).get('totale') != old_totale:
            draft.extracted_payload = payload
            draft.save(update_fields=['extracted_payload'])
        return _draft_extract_json_response(draft, payload, provider, cached=True)

    provider = _resolve_ai_provider(request.user, company)
    if provider == 'gemini' and not _get_gemini_key():
        return JsonResponse({'status': 'error', 'error': 'Chiave API Gemini non configurata.'}, status=400)
    if provider == 'groq' and not _get_groq_key():
        return JsonResponse({'status': 'error', 'error': 'Chiave API Groq non configurata.'}, status=400)

    job_status = _queue_draft_extract(draft, request.user, force=force)
    if job_status == 'ready' and draft.extracted_payload:
        return _draft_extract_json_response(
            draft,
            _refresh_draft_extract_payload(draft, draft.extracted_payload),
            draft.extracted_provider or provider,
            cached=True,
        )

    return JsonResponse({
        'status': 'queued',
        'extract_status': job_status,
        'provider': provider,
        'draft_id': draft.id,
        'data': {'draft_id': draft.id},
    })


@require_auth
def api_acquisition_draft_cancel(request, draft_id):
    if request.method not in ['POST', 'DELETE']:
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    updated = AcquisitionDraft.objects.filter(id=draft_id, company=company, status='pending').update(
        status='cancelled',
        completed_at=timezone.now(),
    )
    if not updated:
        return JsonResponse({'status': 'error', 'error': 'Bozza non trovata o già registrata'}, status=404)
    return JsonResponse({'status': 'success'})


# ── VERSAMENTI ────────────────────────────────────────────────────────────────

def _get_movimenti_cassa_net(company):
    from django.db.models import Sum
    entrate = MovimentoCassa.objects.filter(company=company, tipo=MovimentoCassa.TIPO_ENTRATA).aggregate(s=Sum('importo'))['s'] or 0
    uscite = MovimentoCassa.objects.filter(company=company, tipo=MovimentoCassa.TIPO_USCITA).aggregate(s=Sum('importo'))['s'] or 0
    return _money(entrate) - _money(uscite)


def _get_saldo_cassa_base(company):
    from django.db.models import Sum
    tc = CashClosure.objects.filter(company=company).aggregate(s=Sum('totale_cassetto'))['s'] or 0
    vers = Versamento.objects.filter(company=company).aggregate(s=Sum('importo_versato'))['s'] or 0
    return _money(tc) - _money(vers) + _get_movimenti_cassa_net(company)


def _get_saldo_cassa(company):
    return _get_saldo_cassa_base(company) + _get_setting_money('saldo_cassa_adjustment', company)


def _build_cassa_estratto_conto(company):
    """Ledger cronologico: chiusure (scassettato), versamenti e movimenti cassa."""
    from datetime import datetime as dt

    entries = []

    for c in CashClosure.objects.filter(company=company).only(
        'id', 'date', 'operator', 'totale_cassetto', 'created_at',
    ):
        tc = _money(c.totale_cassetto)
        if tc <= 0:
            continue
        entries.append({
            'sort_date': c.date,
            'sort_ts': c.created_at,
            'kind': 'chiusura',
            'ref_id': c.id,
            'date': c.date.isoformat(),
            'operator': c.operator,
            'descrizione': f'Chiusura cassa — {c.operator}',
            'entrata': float(tc),
            'uscita': None,
        })

    for v in Versamento.objects.filter(company=company).only(
        'id', 'date', 'operator', 'importo_versato', 'note', 'created_at',
    ):
        imp = _money(v.importo_versato)
        if imp <= 0:
            continue
        desc = f'Versamento in banca — {v.operator}'
        if v.note.strip():
            desc = f'{desc} · {v.note.strip()}'
        entries.append({
            'sort_date': v.date,
            'sort_ts': v.created_at,
            'kind': 'versamento',
            'ref_id': v.id,
            'date': v.date.isoformat(),
            'operator': v.operator,
            'descrizione': desc,
            'entrata': None,
            'uscita': float(imp),
        })

    for m in MovimentoCassa.objects.filter(company=company).only(
        'id', 'date', 'operator', 'tipo', 'importo', 'note', 'ricorda_promemoria', 'created_at',
    ):
        imp = _money(m.importo)
        if imp <= 0:
            continue
        if m.note.strip():
            desc = m.note.strip()
        elif m.tipo == MovimentoCassa.TIPO_ENTRATA:
            desc = 'Entrata cassa'
        else:
            desc = 'Uscita cassa'
        entries.append({
            'sort_date': m.date,
            'sort_ts': m.created_at,
            'kind': 'movimento',
            'ref_id': m.id,
            'date': m.date.isoformat(),
            'operator': m.operator,
            'descrizione': desc,
            'entrata': float(imp) if m.tipo == MovimentoCassa.TIPO_ENTRATA else None,
            'uscita': float(imp) if m.tipo == MovimentoCassa.TIPO_USCITA else None,
            'tipo': m.tipo,
            'note': m.note,
            'ricorda_promemoria': m.ricorda_promemoria,
        })

    entries.sort(key=lambda e: (e['sort_date'], e['sort_ts']))

    adj = _get_setting_money('saldo_cassa_adjustment', company)
    if adj != 0:
        first_date = entries[0]['sort_date'] if entries else timezone.localdate()
        entries.insert(0, {
            'sort_date': first_date,
            'sort_ts': dt(1970, 1, 1, tzinfo=timezone.utc),
            'kind': 'rettifica',
            'ref_id': None,
            'date': first_date.isoformat(),
            'operator': '',
            'descrizione': 'Rettifica saldo',
            'entrata': float(adj) if adj > 0 else None,
            'uscita': float(-adj) if adj < 0 else None,
        })

    saldo = Decimal('0')
    righe = []
    for e in entries:
        saldo_prec = saldo
        if e.get('entrata'):
            saldo += _money(e['entrata'])
        if e.get('uscita'):
            saldo -= _money(e['uscita'])
        row = {k: v for k, v in e.items() if k not in ('sort_date', 'sort_ts')}
        row['saldo_precedente'] = float(saldo_prec)
        row['saldo'] = float(saldo)
        righe.append(row)
    return righe


@require_auth
def api_cassa_estratto_conto(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    adj = _get_setting_money('saldo_cassa_adjustment', company)
    return JsonResponse({
        'status': 'success',
        'saldo_cassa': float(_get_saldo_cassa(company)),
        'rettifica_saldo': float(adj),
        'righe': _build_cassa_estratto_conto(company),
    })


@require_auth
def api_versamenti_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    items = Versamento.objects.filter(company=company)
    return JsonResponse({
        'status': 'success',
        'saldo_cassa': float(_get_saldo_cassa(company)),
        'data': [{
            'id': v.id,
            'date': v.date.isoformat(),
            'operator': v.operator,
            'importo_versato': float(v.importo_versato),
            'accantonamento': float(v.accantonamento),
            'saldo_precedente': float(v.saldo_precedente),
            'note': v.note,
            'ricorda_promemoria': v.ricorda_promemoria,
        } for v in items],
    })


@require_auth
def api_versamenti_create(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body)
        date_str = data.get('date', '')
        parsed_date = parse_date(date_str)
        if not parsed_date:
            return JsonResponse({'status': 'error', 'error': 'Data non valida'})
        importo = _money(data.get('importo_versato'))
        accantonamento = _money(data.get('accantonamento'))
        if importo <= 0:
            return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
        if accantonamento < 0 or accantonamento > importo:
            return JsonResponse({'status': 'error', 'error': 'Accantonamento non valido'})
        ricorda = bool(data.get('ricorda_promemoria'))
        from .versamento_cassa import register_versamento
        v, saldo_prec, _ = register_versamento(
            company,
            operator=data.get('operator', ''),
            importo_versato=importo,
            versamento_date=parsed_date,
            note=data.get('note', '').strip(),
            accantonamento=accantonamento,
            ricorda_promemoria=ricorda,
        )
        if accantonamento > 0:
            FondoCassaMovimento.objects.create(
                company=company,
                date=parsed_date,
                tipo=FondoCassaMovimento.TIPO_ENTRATA,
                importo=accantonamento,
                descrizione=f'Accantonamento da versamento del {parsed_date.strftime("%d/%m/%Y")} ({data.get("operator", "")})',
                versamento=v,
            )
        return JsonResponse({'status': 'success', 'id': v.id, 'saldo_precedente': float(saldo_prec)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_versamenti_delete(request, vers_id):
    if request.method != 'DELETE':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company, err = bind_company(request)
        if err:
            return err
        versamento = Versamento.objects.get(id=vers_id, company=company)
        FondoCassaMovimento.objects.filter(versamento=versamento).delete()
        versamento.delete()
        return JsonResponse({'status': 'success'})
    except Versamento.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)


@require_admin
def api_versamenti_update(request, vers_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        company, err = bind_company(request)
        if err:
            return err
        v = Versamento.objects.get(id=vers_id, company=company)
        if 'date' in data:
            parsed = parse_date(data['date'])
            if not parsed:
                return JsonResponse({'status': 'error', 'error': 'Data non valida'})
            v.date = parsed
        if 'operator' in data:
            v.operator = data['operator'].strip()
        if 'importo_versato' in data:
            importo = _money(data['importo_versato'])
            if importo <= 0:
                return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
            v.importo_versato = importo
        if 'accantonamento' in data:
            acc = _money(data['accantonamento'])
            if acc < 0:
                return JsonResponse({'status': 'error', 'error': 'Accantonamento non valido'})
            v.accantonamento = acc
        if 'note' in data:
            v.note = data['note'].strip()
        if 'ricorda_promemoria' in data:
            v.ricorda_promemoria = bool(data['ricorda_promemoria'])
        if v.accantonamento > v.importo_versato:
            return JsonResponse({'status': 'error', 'error': 'Accantonamento non valido'})
        fondo_qs = FondoCassaMovimento.objects.filter(versamento=v)
        if v.accantonamento > 0:
            descrizione = f'Accantonamento da versamento del {v.date.strftime("%d/%m/%Y")} ({v.operator})'
            if fondo_qs.exists():
                fondo_qs.update(importo=v.accantonamento, date=v.date, descrizione=descrizione)
            else:
                FondoCassaMovimento.objects.create(
                    company=company,
                    date=v.date,
                    tipo=FondoCassaMovimento.TIPO_ENTRATA,
                    importo=v.accantonamento,
                    descrizione=descrizione,
                    versamento=v,
                )
        else:
            fondo_qs.delete()
        v.save()
        return JsonResponse({'status': 'success'})
    except Versamento.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ── MOVIMENTI CASSA ───────────────────────────────────────────────────────────

def _serialize_movimento_cassa(m):
    return {
        'id': m.id,
        'date': m.date.isoformat(),
        'operator': m.operator,
        'tipo': m.tipo,
        'importo': float(m.importo),
        'saldo_precedente': float(m.saldo_precedente),
        'note': m.note,
        'ricorda_promemoria': m.ricorda_promemoria,
    }


@require_auth
def api_movimenti_cassa_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    items = MovimentoCassa.objects.filter(company=company)
    return JsonResponse({
        'status': 'success',
        'saldo_cassa': float(_get_saldo_cassa(company)),
        'data': [_serialize_movimento_cassa(m) for m in items],
    })


@require_auth
def api_movimenti_cassa_create(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body)
        parsed_date = parse_date(data.get('date', ''))
        if not parsed_date:
            return JsonResponse({'status': 'error', 'error': 'Data non valida'})
        tipo = data.get('tipo', '').strip().upper()
        if tipo not in (MovimentoCassa.TIPO_ENTRATA, MovimentoCassa.TIPO_USCITA):
            return JsonResponse({'status': 'error', 'error': 'Tipo movimento non valido'})
        importo = _money(data.get('importo'))
        if importo <= 0:
            return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
        saldo_prec = _get_saldo_cassa(company)
        m = MovimentoCassa.objects.create(
            company=company,
            date=parsed_date,
            operator=data.get('operator', '').strip(),
            tipo=tipo,
            importo=importo,
            saldo_precedente=saldo_prec,
            note=data.get('note', '').strip(),
            ricorda_promemoria=bool(data.get('ricorda_promemoria')),
        )
        return JsonResponse({'status': 'success', 'id': m.id, 'saldo_precedente': float(saldo_prec)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_movimenti_cassa_delete(request, mov_id):
    if request.method != 'DELETE':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company, err = bind_company(request)
        if err:
            return err
        MovimentoCassa.objects.get(id=mov_id, company=company).delete()
        return JsonResponse({'status': 'success'})
    except MovimentoCassa.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)


@require_admin
def api_movimenti_cassa_update(request, mov_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        company, err = bind_company(request)
        if err:
            return err
        m = MovimentoCassa.objects.get(id=mov_id, company=company)
        if 'date' in data:
            parsed = parse_date(data['date'])
            if not parsed:
                return JsonResponse({'status': 'error', 'error': 'Data non valida'})
            m.date = parsed
        if 'operator' in data:
            m.operator = data['operator'].strip()
        if 'tipo' in data:
            tipo = data['tipo'].strip().upper()
            if tipo not in (MovimentoCassa.TIPO_ENTRATA, MovimentoCassa.TIPO_USCITA):
                return JsonResponse({'status': 'error', 'error': 'Tipo movimento non valido'})
            m.tipo = tipo
        if 'importo' in data:
            importo = _money(data['importo'])
            if importo <= 0:
                return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
            m.importo = importo
        if 'note' in data:
            m.note = data['note'].strip()
        if 'ricorda_promemoria' in data:
            m.ricorda_promemoria = bool(data['ricorda_promemoria'])
        m.save()
        return JsonResponse({'status': 'success'})
    except MovimentoCassa.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ── FONDO CASSA ───────────────────────────────────────────────────────────────

def _get_fondo_cassa(company):
    from django.db.models import Sum
    entrate = FondoCassaMovimento.objects.filter(company=company, tipo=FondoCassaMovimento.TIPO_ENTRATA).aggregate(s=Sum('importo'))['s'] or 0
    uscite = FondoCassaMovimento.objects.filter(company=company, tipo=FondoCassaMovimento.TIPO_USCITA).aggregate(s=Sum('importo'))['s'] or 0
    return _money(entrate) - _money(uscite)


def _serialize_fondo_cassa_movimento(m):
    return {
        'id': m.id,
        'date': m.date.isoformat(),
        'tipo': m.tipo,
        'importo': float(m.importo),
        'descrizione': m.descrizione,
        'versamento_id': m.versamento_id,
    }


@require_auth
def api_fondo_cassa_list(request):
    if request.method != 'GET':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    movimenti = FondoCassaMovimento.objects.filter(company=company).select_related('versamento')
    return JsonResponse({
        'status': 'success',
        'totale': float(_get_fondo_cassa(company)),
        'data': [_serialize_fondo_cassa_movimento(m) for m in movimenti],
    })


@require_admin
def api_fondo_cassa_create(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body)
        parsed_date = parse_date(data.get('date', ''))
        if not parsed_date:
            return JsonResponse({'status': 'error', 'error': 'Data non valida'})
        tipo = data.get('tipo', '').strip().upper()
        if tipo not in (FondoCassaMovimento.TIPO_ENTRATA, FondoCassaMovimento.TIPO_USCITA):
            return JsonResponse({'status': 'error', 'error': 'Tipo movimento non valido'})
        importo = _money(data.get('importo'))
        if importo <= 0:
            return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
        m = FondoCassaMovimento.objects.create(
            company=company,
            date=parsed_date,
            tipo=tipo,
            importo=importo,
            descrizione=data.get('descrizione', '').strip(),
        )
        return JsonResponse({'status': 'success', 'id': m.id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@require_admin
def api_fondo_cassa_delete(request, mov_id):
    if request.method != 'DELETE':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        company, err = bind_company(request)
        if err:
            return err
        FondoCassaMovimento.objects.get(id=mov_id, company=company).delete()
        return JsonResponse({'status': 'success'})
    except FondoCassaMovimento.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)


@require_admin
def api_fondo_cassa_update(request, mov_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=405)
    try:
        data = json.loads(request.body)
        company, err = bind_company(request)
        if err:
            return err
        m = FondoCassaMovimento.objects.get(id=mov_id, company=company)
        if m.versamento_id:
            return JsonResponse({'status': 'error', 'error': 'Movimento da versamento: modifica dal versamento collegato'}, status=400)
        if 'date' in data:
            parsed = parse_date(data['date'])
            if not parsed:
                return JsonResponse({'status': 'error', 'error': 'Data non valida'})
            m.date = parsed
        if 'tipo' in data:
            tipo = data['tipo'].strip().upper()
            if tipo not in (FondoCassaMovimento.TIPO_ENTRATA, FondoCassaMovimento.TIPO_USCITA):
                return JsonResponse({'status': 'error', 'error': 'Tipo movimento non valido'})
            m.tipo = tipo
        if 'importo' in data:
            importo = _money(data['importo'])
            if importo <= 0:
                return JsonResponse({'status': 'error', 'error': 'Importo deve essere maggiore di zero'})
            m.importo = importo
        if 'descrizione' in data:
            m.descrizione = data['descrizione'].strip()
        m.save()
        return JsonResponse({'status': 'success'})
    except FondoCassaMovimento.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Non trovato'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)
