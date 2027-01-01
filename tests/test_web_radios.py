import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import sys

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import web

class TestWebRadios(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        base = '/music/'
        self.idx = self.root / 'index.tsv'
        self.idx.write_text(
            f'vid_valeria\t{base}Valeria Castro/con cariño y con cuidado/cuídate.opus\n'
            f'vid_oreja\t{base}La Oreja de Van Gogh/Lo Que Te Conté/Cuídate.opus\n'
            f'vid_forster\t{base}Michael Forster/Sencillos/Solo Piano.opus\n',
            encoding='utf-8'
        )
        self.nav_db = self.root / 'navidrome.db'
        con = sqlite3.connect(self.nav_db)
        con.execute('CREATE TABLE media_file (id TEXT, path TEXT, artist TEXT, title TEXT, album TEXT, duration INT, missing INT, library_id INT DEFAULT 1)')
        con.execute('CREATE TABLE library (id INTEGER PRIMARY KEY, path TEXT)')
        con.execute("INSERT INTO library VALUES (1, '/music')")
        con.execute('CREATE TABLE user (id TEXT, user_name TEXT)')
        con.execute('CREATE TABLE user_library (user_id TEXT, library_id INT)')
        con.execute('CREATE TABLE annotation (item_id TEXT, item_type TEXT, play_count INT, starred INT)')
        con.executemany(
            'INSERT INTO media_file VALUES (?, ?, ?, ?, ?, ?, 0, 1)',
            [
                ('id1', 'Valeria Castro/con cariño y con cuidado/cuídate.opus', 'Valeria Castro', 'cuídate', 'con cariño y con cuidado', 180),
                ('id2', 'La Oreja de Van Gogh/Lo Que Te Conté/Cuídate.opus', 'La Oreja de Van Gogh', 'Cuídate', 'Lo Que Te Conté', 190),
                ('id3', 'Michael Forster/Sencillos/Solo Piano.opus', 'Michael Forster', 'Solo Piano', 'Sencillos', 150),
                ('id4', 'Piezas • Jayder/Sencillos/Rear Window.opus', 'Piezas • Jayder', 'Rear Window', 'Sencillos', 200),
                ('id5', 'Kapo/Sencillos/Ohnana.opus', 'Kapo', 'Ohnana', 'Sencillos', 185),
            ]
        )
        con.commit()
        con.close()

        self.esc_db = self.root / 'escuchas.db'
        econ = sqlite3.connect(self.esc_db)
        econ.execute('CREATE TABLE generos (artista TEXT PRIMARY KEY, genero TEXT, fuente TEXT, ts INT)')
        econ.execute('CREATE TABLE escuchas (id INTEGER PRIMARY KEY, ts INT, track_id TEXT, artistas TEXT, titulo TEXT, origen TEXT)')
        econ.executemany(
            'INSERT INTO generos VALUES (?, ?, "test", 1)',
            [
                ('Michael Forster', 'clasica'),
                ('Piezas', 'rap'),
                ('Kapo', 'reggaeton'),
                ('Valeria Castro', 'folk'),
            ]
        )
        econ.commit()
        econ.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_familias_separan_clasica_de_vocal(self):
        self.assertEqual(web.FAMILIAS['Tranquila'], ['clasica'])
        self.assertIn('folk', web.FAMILIAS['Pop'])
        self.assertIn('jazz', web.FAMILIAS['Pop'])
        self.assertNotIn('folk', web.FAMILIAS['Tranquila'])

    def test_resolver_video_en_indice_homonimos(self):
        with patch.object(web, 'INDEX', self.idx), patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'):
            vid_val = web.resolver_video_en_indice('Valeria Castro', 'cuídate')
            vid_lovg = web.resolver_video_en_indice('La Oreja de Van Gogh', 'Cuídate')
            self.assertEqual(vid_val, 'vid_valeria')
            self.assertEqual(vid_lovg, 'vid_oreja')
            self.assertIsNone(web.resolver_video_en_indice('Artista Inexistente', 'cuídate'))

    def test_basura_radio_regex(self):
        self.assertIsNotNone(web._BASURA_RADIO.search('Top Hits Mashup 2025'))
        self.assertIsNotNone(web._BASURA_RADIO.search('Cancion (Karaoke Version)'))
        self.assertIsNotNone(web._BASURA_RADIO.search('Non Stop DJ Mix'))
        self.assertIsNone(web._BASURA_RADIO.search('Valeria Castro - cuídate'))

    def test_api_mezcla_filtra_choque_clasica_y_basura(self):
        fake_watch = {
            'tracks': [
                {'videoId': 'vid_forster', 'title': 'Solo Piano', 'artists': [{'name': 'Michael Forster'}]},
                {'videoId': 'vid_rap', 'title': 'Rear Window', 'artists': [{'name': 'Piezas'}], 'length': '3:20'},
                {'videoId': 'vid_mashup', 'title': 'Mega Mashup 2025', 'artists': [{'name': 'Michael Forster'}], 'length': '3:00'},
                {'videoId': 'vid_piano2', 'title': 'Calm River', 'artists': [{'name': 'Michael Forster'}], 'length': '2:30'},
            ]
        }
        fake_yt = MagicMock()
        fake_yt.get_watch_playlist.return_value = fake_watch
        with patch.object(web, 'INDEX', self.idx), \
             patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'), \
             patch.object(web, 'ESCUCHAS', self.esc_db), \
             patch.object(web, 'api', return_value=fake_yt):
            client = web.app.test_client()
            resp = client.get('/api/mezcla?artista=Michael+Forster&titulo=Solo+Piano&n=10')
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            ids = [p['id'] for p in data['temas']]
            # vid_forster is seed; vid_rap rejected (clasica vs rap); vid_mashup rejected (_BASURA_RADIO)
            self.assertEqual(ids, ['vid_forster', 'vid_piano2'])

    def test_api_mezcla_sin_tope_50_e_incluir_semilla_y_excluir(self):
        fake_tracks = [
            {'videoId': 'vid_seed_001', 'title': 'Seed Track', 'artists': [{'name': 'Artist 0'}], 'length': '3:10'}
        ] + [
            {
                'videoId': f'vid_extra_{i:03d}',
                'title': f'Track {i}',
                'artists': [{'name': f'Artist {i}'}],
                'length': '3:20',
            }
            for i in range(1, 70)
        ]
        fake_yt = MagicMock()
        fake_yt.get_watch_playlist.return_value = {'tracks': fake_tracks}
        with patch.object(web, 'INDEX', self.idx), \
             patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'), \
             patch.object(web, 'ESCUCHAS', self.esc_db), \
             patch.object(web, 'api', return_value=fake_yt):
            client = web.app.test_client()
            resp = client.get('/api/mezcla?video=vid_seed_001&artista=Artist+0&n=60')
            self.assertEqual(resp.status_code, 200)
            ids = [p['id'] for p in resp.get_json()['temas']]
            self.assertEqual(len(ids), 60)
            self.assertEqual(ids[0], 'vid_seed_001')
            # solo la semilla va marcada, para que la app no la repita
            marcadas = [p['id'] for p in resp.get_json()['temas'] if p.get('semilla')]
            self.assertEqual(marcadas, ['vid_seed_001'])

            resp2 = client.get(
                '/api/mezcla?video=vid_seed_001&artista=Artist+0&n=10'
                '&incluir_semilla=0&excluir=vid_extra_001,vid_extra_002'
            )
            self.assertEqual(resp2.status_code, 200)
            ids2 = [p['id'] for p in resp2.get_json()['temas']]
            self.assertEqual(len(ids2), 10)
            self.assertNotIn('vid_seed_001', ids2)
            self.assertNotIn('vid_extra_001', ids2)
            self.assertNotIn('vid_extra_002', ids2)

            excluir_todos = ','.join(t['videoId'] for t in fake_tracks)
            resp3 = client.get(f'/api/mezcla?video=vid_seed_001&n=10&incluir_semilla=0&excluir={excluir_todos}')
            self.assertEqual(resp3.status_code, 200)
            self.assertEqual(resp3.get_json()['temas'], [])

    def test_api_mezcla_filtros_basura_duracion_duplicados_y_genero(self):
        econ = sqlite3.connect(self.esc_db)
        econ.executemany(
            'INSERT OR REPLACE INTO generos VALUES (?, ?, "test", 1)',
            [
                ('rock band', 'rock'),
                ('Pop Singer', 'pop'),
                ('Unknown Indie', 'otros'),
            ]
        )
        econ.commit()
        econ.close()
        fake_tracks = [
            {'videoId': 'vid_hop_0001', 'title': 'Hop Seed', 'artists': [{'name': 'Pop Singer'}], 'length': '3:20'},
            {'videoId': 'vid_short_01', 'title': 'Intro Skit', 'artists': [{'name': 'Rock Band'}], 'length': '0:25'},
            {'videoId': 'vid_long_001', 'title': 'Marathon Mix', 'artists': [{'name': 'Rock Band'}], 'length': '22:00'},
            {'videoId': 'vid_sped_001', 'title': 'Cool Song (Sped Up)', 'artists': [{'name': 'Rock Band'}], 'length': '2:40'},
            {'videoId': 'vid_slow_001', 'title': 'Cool Song (Slowed + Reverb)', 'artists': [{'name': 'Pop Singer'}], 'length': '4:10'},
            {'videoId': 'vid_pod_0001', 'title': 'Music Podcast Ep 4', 'artists': [{'name': 'Pop Singer'}], 'length': '5:00'},
            {'videoId': 'vid_reg_0001', 'title': 'Ohnana', 'artists': [{'name': 'Kapo'}], 'length': '3:15'},
            {'videoId': 'vid_cla_0001', 'title': 'Solo Piano', 'artists': [{'name': 'Michael Forster'}], 'length': '3:30'},
            {'videoId': 'vid_ok_00001', 'title': 'Anthem', 'artists': [{'name': 'Rock Band'}], 'length': '3:45'},
            {'videoId': 'vid_ok_dup01', 'title': 'Anthem (Official Video)', 'artists': [{'name': 'Rock Band'}], 'length': '3:45'},
            {'videoId': 'vid_ok_00002', 'title': 'Mystery Song', 'artists': [{'name': 'Unknown Indie'}], 'length': '3:12'},
            {'videoId': 'vid_ok_00003', 'title': 'Fresh Air', 'artists': [{'name': 'NoEnDB'}], 'length': '3:05'},
        ]
        fake_yt = MagicMock()
        fake_yt.get_watch_playlist.return_value = {'tracks': fake_tracks}
        with patch.object(web, 'INDEX', self.idx), \
             patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'), \
             patch.object(web, 'ESCUCHAS', self.esc_db), \
             patch.object(web, 'api', return_value=fake_yt):
            client = web.app.test_client()
            resp = client.get(
                '/api/mezcla?video=vid_hop_0001&artista=Pop+Singer&semilla_artista=Rock+Band&n=10&incluir_semilla=0'
            )
            self.assertEqual(resp.status_code, 200)
            ids = [p['id'] for p in resp.get_json()['temas']]
            self.assertEqual(ids, ['vid_ok_00001', 'vid_ok_00002', 'vid_ok_00003'])

    def test_api_mezcla_tope_artista_y_sin_seguidos(self):
        fake_tracks = [
            {'videoId': 'vid_seed_art', 'title': 'Seed', 'artists': [{'name': 'Main'}], 'length': '3:00'},
            {'videoId': 'vid_a1_00001', 'title': 'A1', 'artists': [{'name': 'Alpha'}], 'length': '3:00'},
            {'videoId': 'vid_a1_00002', 'title': 'A2', 'artists': [{'name': 'Alpha'}], 'length': '3:05'},
            {'videoId': 'vid_a1_00003', 'title': 'A3', 'artists': [{'name': 'Alpha'}], 'length': '3:10'},
            {'videoId': 'vid_b1_00001', 'title': 'B1', 'artists': [{'name': 'Beta'}], 'length': '3:15'},
            {'videoId': 'vid_c1_00001', 'title': 'C1', 'artists': [{'name': 'Gamma'}], 'length': '3:20'},
            {'videoId': 'vid_d1_00001', 'title': 'D1', 'artists': [{'name': 'Delta'}], 'length': '3:25'},
        ]
        fake_yt = MagicMock()
        fake_yt.get_watch_playlist.return_value = {'tracks': fake_tracks}
        with patch.object(web, 'INDEX', self.idx), \
             patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'), \
             patch.object(web, 'ESCUCHAS', self.esc_db), \
             patch.object(web, 'api', return_value=fake_yt):
            client = web.app.test_client()
            resp = client.get('/api/mezcla?video=vid_seed_art&artista=Main&n=5&incluir_semilla=0')
            self.assertEqual(resp.status_code, 200)
            temas = resp.get_json()['temas']
            ids = [p['id'] for p in temas]
            self.assertNotIn('vid_a1_00003', ids)
            self.assertEqual(len(ids), 5)
            artistas = [p['artista'] for p in temas]
            for i in range(1, len(artistas)):
                self.assertNotEqual(artistas[i], artistas[i - 1])

    def test_api_mixup_no_mezcla_clasica_con_rap(self):
        with patch.object(web, 'NAVIDROME', f'file:{self.nav_db}?mode=ro'), \
             patch.object(web, 'ESCUCHAS', self.esc_db), \
             patch.object(web, 'MIN_TEMAS_FAMILIA', 1):
            client = web.app.test_client()
            resp = client.get('/api/mixup?familia=Tranquila&n=10')
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data['familia'], 'Tranquila')
            artistas = {p['artista'] for p in data['temas']}
            self.assertEqual(artistas, {'Michael Forster'})
            self.assertNotIn('Piezas • Jayder', artistas)
            self.assertNotIn('Kapo', artistas)

    def test_live_mixup_all_families_coherent(self):
        import config
        import os
        if not os.environ.get('MUSIKITA_STATE_DIR'):
            self.skipTest('requiere el entorno de produccion (/etc/ytm/musikita.env)')
        if not config.has_navidrome_db(web.NAVIDROME) or not web.ESCUCHAS.is_file():
            self.skipTest('requiere navidrome.db y escuchas.db reales')
        client = web.app.test_client()
        for fam in ('Tranquila', 'Rap y trap', 'Urbano latino', 'Pop', 'Electronica'):
            resp = client.get(f'/api/mixup?familia={fam}&n=20')
            self.assertEqual(resp.status_code, 200, f'fallo en familia {fam}')
            data = resp.get_json()
            self.assertEqual(data['familia'], fam)
            self.assertTrue(len(data['temas']) >= 5)

if __name__ == '__main__':
    unittest.main()
