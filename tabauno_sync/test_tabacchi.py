import sqlite3
import tempfile
import unittest
from pathlib import Path

from tabauno_sync.tabacchi import extract_tabacchi_data


def _db(path, script, rows=()):
    connection = sqlite3.connect(path)
    connection.executescript(script)
    for sql, values in rows:
        connection.executemany(sql, values)
    connection.commit()
    connection.close()


class ExtractTabacchiTests(unittest.TestCase):
    def test_prende_id_massimo_e_vendite_settore_01(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO tabacchi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, '201', 'CHESTERFIELD  BLUE  KS DA 20 A.', 'SIGARETTE', 5.8, 290, 200, 10),
                (9, '201', 'CHESTERFIELD BLUE KS DA 20 A.', 'SIGARETTE', 5.8, 290, 200, 96),
                (2, '999', 'SENZA VENDITE', 'SIGARETTE', 5, 250, 200, 5),
            ]),
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, 'K0011', '11 - LEVIA RUBY WALTZ',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 27),
                (2, 'V0PYU', 'VEEV ONE BLUE MINT', 'SIGARETTE ELETTRONICHE', 8.9, 1, 5, 10),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                ('2026-11-16', '01', '201', 7),
                ('2026-11-15', '01', '201', 4),
                ('2026-11-16', '90', '201', 50),
                ('2026-11-16', '20', 'K0011', 2),
                ('2026-11-15', '20', 'V0PYU', 1),
                ('2026-10-01', '02', '', 1),
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [
            ('INSERT INTO Tabacchi VALUES (?, ?, ?, ?)', [
                (1, '2026-11-15', '201', 10),
                (4, '2026-11-15', '201', 40),
                (2, '2026-10-19', '201', 7),
            ]),
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?)', [
                (1, '2026-11-15', 'K0011', 20),
                (2, '2026-11-15', 'V0PYU', 8),
            ]),
        ])
        payload = extract_tabacchi_data(tabauno, storico, magx, '2026-11-17')
        self.assertEqual(payload['ultimo_giorno_chiuso'], '2026-11-16')
        # Solo aperture nelle ultime 4 settimane (2026-10-01 è fuori finestra).
        self.assertEqual(payload['giorni_apertura'], ['2026-11-15', '2026-11-16'])
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertEqual(set(by_aams), {'201', 'K0011', 'V0PYU'})
        art = by_aams['201']
        self.assertEqual(art['descrizione'], 'CHESTERFIELD BLUE KS DA 20 A.')
        self.assertEqual(art['giacenza'], 96)
        self.assertEqual(art['tipo'], 'tabacco')
        self.assertEqual(art['vendite_giornaliere'], {'2026-11-15': 4.0, '2026-11-16': 7.0})
        self.assertEqual(art['giacenze_fine_giorno']['2026-11-15'], 40.0)
        self.assertEqual(art['giacenze_fine_giorno']['2026-10-19'], 7.0)
        self.assertEqual(by_aams['K0011']['tipo'], 'dispositivo')
        self.assertEqual(by_aams['K0011']['pacstecca'], 10)
        self.assertEqual(by_aams['K0011']['giacenze_fine_giorno']['2026-11-15'], 20.0)
        self.assertEqual(by_aams['V0PYU']['categoria'], 'SIGARETTE ELETTRONICHE')
        self.assertTrue(payload['letto_alle'])
        ana = {row['aams']: row for row in payload['anagrafica']}
        self.assertEqual(set(ana), {'201', '999', 'K0011', 'V0PYU'})
        self.assertEqual(ana['999']['descrizione'], 'SENZA VENDITE')
        self.assertNotIn('vendite_giornaliere', ana['999'])
        self.assertNotIn('999', by_aams)
        self.assertEqual(payload['anagrafica_fonte'], 'negozio')

    def test_anagrafica_include_disponibili_ordine_tab(self):
        """Prodotti solo in OrdineTab.db (Disponibili Logista) entrano nel catalogo."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        ordine_tab = root / 'OrdineTab.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO tabacchi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, '201', 'CHESTERFIELD BLUE KS', 'SIGARETTE', 5.8, 290, 200, 10),
            ]),
        ])
        _db(ordine_tab, """
            CREATE TABLE Tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Tabacchi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, '201', 'CHESTERFIELD BLUE KS LOGISTA', 'SIGARETTE', 5.8, 290, 200, 0),
                (2, '21808', 'AVANTI AMMEZZATO CLASSICO', 'SIGARI', 12.5, 0, 5, 0),
            ]),
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, 'ED052', 'BLU ACE KIT', 'SIGARETTE ELETTRONICHE', 34.9, 1, 5, 0),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                ('2026-11-16', '01', '201', 1),
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """)
        payload = extract_tabacchi_data(
            tabauno, storico, magx, '2026-11-17', ordine_tab_db=str(ordine_tab),
        )
        ana = {row['aams']: row for row in payload['anagrafica']}
        self.assertEqual(payload['anagrafica_fonte'], 'ordine_tab+negozio')
        self.assertIn('21808', ana)
        self.assertEqual(ana['21808']['descrizione'], 'AVANTI AMMEZZATO CLASSICO')
        self.assertEqual(ana['21808']['tipo'], 'tabacco')
        self.assertIn('ED052', ana)
        self.assertEqual(ana['ED052']['tipo'], 'dispositivo')
        # OrdineTab sovrascrive la scheda negozio per i comuni.
        self.assertEqual(ana['201']['descrizione'], 'CHESTERFIELD BLUE KS LOGISTA')

    def test_dispositivi_classici_su_codice_logista_non_su_id(self):
        """Dispositivi non-solidi: in cassa conta il codice Logista (criterio originale).

        Il remap ID→codice resta solo per i solidi; altrimenti l'ordine si gonfia.
        """
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        ordine_tab = root / 'OrdineTab.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (42, 'V0PYU', 'VEEV ONE BLUE MINT', 'SIGARETTE ELETTRONICHE', 8.9, 1, 5, 12),
            ]),
        ])
        _db(ordine_tab, """
            CREATE TABLE Tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, 'V0PYU', 'VEEV ONE BLUE MINT LOGISTA', 'SIGARETTE ELETTRONICHE', 8.9, 1, 5, 0),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                # Solo il codice Logista conta per i dispositivi classici
                ('2026-11-16', '20', 'V0PYU', 3),
                ('2026-11-15', '20', 'V0PYU', 2),
                ('2026-11-16', '20', '42', 9),  # ID riga: ignorato (non solido)
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?)', [
                (1, '2026-11-15', 'V0PYU', 10),
                (2, '2026-11-16', 'V0PYU', 7),
            ]),
        ])
        payload = extract_tabacchi_data(
            tabauno, storico, magx, '2026-11-17', ordine_tab_db=str(ordine_tab),
        )
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertIn('V0PYU', by_aams)
        self.assertNotIn('42', by_aams)
        art = by_aams['V0PYU']
        self.assertEqual(art['tipo'], 'dispositivo')
        self.assertEqual(art['vendite_giornaliere'], {'2026-11-15': 2.0, '2026-11-16': 3.0})
        self.assertEqual(art['giacenze_fine_giorno']['2026-11-16'], 7.0)
        self.assertEqual(art['giacenza'], 12.0)
        ana = {row['aams']: row for row in payload['anagrafica']}
        self.assertEqual(ana['V0PYU']['giacenza'], 12.0)

    def test_solidi_levia_anche_con_settore_non_20(self):
        """Solidi (LEVIA) in anagrafica Dispositivi: vendite anche se CodiceSettore ≠ 20."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (55, 'K00ST', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 18),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                # Settore diverso da 20 + ID numerico (caso reale solidi)
                ('2026-11-16', '21', '55', 4),
                ('2026-11-15', '21', '55', 1),
                ('2026-11-16', '02', '999', 9),  # caffè: ignorato
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Solidi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [
            ('INSERT INTO Solidi VALUES (?, ?, ?, ?)', [
                (1, '2026-11-16', '55', 14),
            ]),
        ])
        payload = extract_tabacchi_data(tabauno, storico, magx, '2026-11-17')
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertIn('K00ST', by_aams)
        self.assertNotIn('55', by_aams)
        art = by_aams['K00ST']
        self.assertEqual(art['tipo'], 'dispositivo')
        self.assertEqual(art['categoria'], 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO')
        self.assertEqual(art['vendite_giornaliere'], {'2026-11-15': 1.0, '2026-11-16': 4.0})
        self.assertEqual(art['giacenze_fine_giorno']['2026-11-16'], 14.0)
        self.assertNotIn('999', by_aams)

    def test_solidi_codice_corto_unito_a_k_logista(self):
        """Negozio IdArticolo=11 + OrdineTab K0011 + vendite su «11» → stats su K0011.

        Caso reale LEVIA STRAWBERRY: in TabaUno le settimane sono su K0011, in cassa
        l'IdArticolo è il progressivo corto della descrizione («11 - LEVIA…»).
        """
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        ordine_tab = root / 'OrdineTab.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (87, '11', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 24),
                (9, 'K0009', '9 - LEVIA DEEP MINT',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 2),
            ]),
        ])
        _db(ordine_tab, """
            CREATE TABLE Tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, 'K0011', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 0),
                (2, 'K0009', '9 - LEVIA DEEP MINT',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 0),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                # Vendite sul codice corto, non su K0011
                ('2026-11-16', '20', '11', 11),
                ('2026-11-10', '20', '11', 6),
                ('2026-11-03', '20', '11', 15),
                ('2026-11-16', '20', 'K0009', 2),
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?)', [
                (1, '2026-11-16', '11', 24),
                (2, '2026-11-16', 'K0009', 2),
            ]),
        ])
        payload = extract_tabacchi_data(
            tabauno, storico, magx, '2026-11-17', ordine_tab_db=str(ordine_tab),
        )
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertIn('K0011', by_aams)
        self.assertNotIn('11', by_aams)
        art = by_aams['K0011']
        self.assertEqual(art['giacenza'], 24.0)
        self.assertEqual(art['vendite_giornaliere']['2026-11-16'], 11.0)
        self.assertEqual(art['vendite_giornaliere']['2026-11-10'], 6.0)
        self.assertEqual(art['vendite_giornaliere']['2026-11-03'], 15.0)
        self.assertIn('K0009', by_aams)
        ana = {row['aams']: row for row in payload['anagrafica']}
        self.assertEqual(ana['K0011']['giacenza'], 24.0)
        self.assertNotIn('11', ana)

    def test_solidi_vendite_su_corto_con_anagrafica_gia_k(self):
        """Negozio già K0011, cassa vende con IdArticolo «11»."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (87, 'K0011', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 24),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                ('2026-11-16', '20', '11', 8),
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [])
        payload = extract_tabacchi_data(tabauno, storico, magx, '2026-11-17')
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertIn('K0011', by_aams)
        self.assertNotIn('11', by_aams)
        self.assertEqual(by_aams['K0011']['vendite_giornaliere'], {'2026-11-16': 8.0})
        self.assertEqual(by_aams['K0011']['giacenza'], 24.0)

    def test_corto_solido_vince_su_id_dispositivo_11(self):
        """Se un altro dispositivo ha ID=11, le vendite su «11» restano a K0011."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        tabauno = root / 'TabaUno.db'
        storico = root / 'TabaUnoStorico.db'
        magx = root / 'Db_MagX.db'
        ordine_tab = root / 'OrdineTab.db'
        _db(tabauno, """
            CREATE TABLE tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (11, 'DL015', 'CAP ROSE', 'SIGARETTE ELETTRONICHE', 15, 1, 1, 3),
                (87, 'K0011', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 24),
            ]),
        ])
        _db(ordine_tab, """
            CREATE TABLE Tabacchi (
                ID INTEGER, CodiceAams TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo REAL, PrezzoKG REAL, MinimoOrdine REAL, Giacenza REAL
            );
            CREATE TABLE Dispositivi (
                ID INTEGER, IdArticolo TEXT, Descrizione TEXT, Categoria TEXT,
                Prezzo1 REAL, MinimoOrdine REAL, Pacstecca REAL, Giacenza REAL
            );
        """, [
            ('INSERT INTO Dispositivi VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                (1, 'K0011', '11 - LEVIA STRAWBERRY',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 0),
                (2, 'K0099', '99 - FANTOMA CATALOGO',
                 'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO', 5.5, 1, 10, 0),
            ]),
        ])
        _db(storico, """
            CREATE TABLE StoricoCassa (
                Data TEXT, CodiceSettore TEXT, IdArticolo TEXT, Qta REAL
            );
        """, [
            ('INSERT INTO StoricoCassa VALUES (?, ?, ?, ?)', [
                ('2026-11-16', '20', '11', 11),
                # 99 non è in negozio: non deve diventare K0099 da settore a caso
                ('2026-11-16', '05', '99', 50),
            ]),
        ])
        _db(magx, """
            CREATE TABLE Tabacchi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
            CREATE TABLE Dispositivi (IdRow INTEGER, Data TEXT, IdArticolo TEXT, Giacenza REAL);
        """, [])
        payload = extract_tabacchi_data(
            tabauno, storico, magx, '2026-11-17', ordine_tab_db=str(ordine_tab),
        )
        by_aams = {art['aams']: art for art in payload['articoli']}
        self.assertIn('K0011', by_aams)
        self.assertEqual(by_aams['K0011']['vendite_giornaliere']['2026-11-16'], 11.0)
        self.assertNotIn('K0099', by_aams)
        self.assertNotIn('DL015', by_aams)  # ID 11 non ruba le vendite


if __name__ == '__main__':
    unittest.main()
