SIDEBAR_ITEMS = [
    {'id': 'dashboard', 'label': 'Dashboard', 'admin_only': True},
    {'id': 'chiusure', 'label': 'Chiusure Cassa', 'admin_only': True},
    {'id': 'acquisisci-ai', 'label': 'Acquisisci con IA', 'admin_only': False},
    {'id': 'versamenti', 'label': 'Versamenti', 'admin_only': False},
    {'id': 'movimenti', 'label': 'Movimenti', 'admin_only': False},
    {'id': 'fondo-cassa', 'label': 'Fondo Cassa', 'admin_only': False},
    {'id': 'ricevute', 'label': 'Ricevute', 'admin_only': False},
    {'id': 'ordini', 'label': 'Ordini', 'admin_only': False},
    {'id': 'statistiche', 'label': 'Statistiche', 'admin_only': False},
    {'id': 'credenziali-portali', 'label': 'Credenziali portali', 'admin_only': True},
    {'id': 'impostazioni', 'label': 'Impostazioni', 'admin_only': False},
]

ALL_MENU_IDS = {item['id'] for item in SIDEBAR_ITEMS}
DEFAULT_ADMIN_MENU = [item['id'] for item in SIDEBAR_ITEMS]
DEFAULT_USER_MENU = [item['id'] for item in SIDEBAR_ITEMS if not item['admin_only']]


def default_sidebar_menu(is_admin):
    return list(DEFAULT_ADMIN_MENU if is_admin else DEFAULT_USER_MENU)


def normalize_sidebar_menu(menu_ids, is_admin):
    selected = [item_id for item_id in (menu_ids or []) if item_id in ALL_MENU_IDS]
    if not selected:
        return default_sidebar_menu(is_admin)
    # Menu salvati prima di Statistiche: aggiunge la voce dopo Ordini.
    if 'statistiche' not in selected:
        if 'ordini' in selected:
            selected.insert(selected.index('ordini') + 1, 'statistiche')
        else:
            selected.append('statistiche')
    # Menu salvati prima di Credenziali portali: solo admin.
    if is_admin and 'credenziali-portali' not in selected:
        if 'impostazioni' in selected:
            selected.insert(selected.index('impostazioni'), 'credenziali-portali')
        else:
            selected.append('credenziali-portali')
    if not is_admin:
        admin_ids = {item['id'] for item in SIDEBAR_ITEMS if item['admin_only']}
        selected = [item_id for item_id in selected if item_id not in admin_ids]
    return [item['id'] for item in SIDEBAR_ITEMS if item['id'] in selected]
