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
