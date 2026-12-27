from django.test import SimpleTestCase

from .nav_permissions import normalize_sidebar_menu


class NormalizeSidebarMenuTests(SimpleTestCase):
    def test_statistiche_si_puo_togliere(self):
        menu = normalize_sidebar_menu(
            ['acquisisci-ai', 'versamenti', 'ordini', 'impostazioni'],
            is_admin=False,
        )
        self.assertEqual(menu, ['acquisisci-ai', 'versamenti', 'ordini', 'impostazioni'])
        self.assertNotIn('statistiche', menu)

    def test_statistiche_resta_se_selezionata(self):
        menu = normalize_sidebar_menu(
            ['ordini', 'statistiche', 'impostazioni'],
            is_admin=False,
        )
        self.assertEqual(menu, ['ordini', 'statistiche', 'impostazioni'])

    def test_chiusure_si_puo_assegnare_a_un_utente(self):
        menu = normalize_sidebar_menu(
            ['chiusure', 'acquisisci-ai', 'impostazioni'],
            is_admin=False,
        )
        self.assertEqual(menu, ['chiusure', 'acquisisci-ai', 'impostazioni'])

    def test_menu_predefinito_utente_senza_chiusure(self):
        from .nav_permissions import default_sidebar_menu
        self.assertNotIn('chiusure', default_sidebar_menu(False))
        self.assertIn('chiusure', default_sidebar_menu(True))
