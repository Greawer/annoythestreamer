import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import client
import routes


# Needs a disposable MongoDB server; every test uses its own throwaway database.
TEST_MONGODB_URI = os.getenv('ATS_TEST_MONGODB_URI')


@unittest.skipUnless(TEST_MONGODB_URI, 'ATS_TEST_MONGODB_URI not set')
class DatabaseInitializationTests(unittest.TestCase):
    def setUp(self):
        self.mongo = MongoClient(TEST_MONGODB_URI, serverSelectionTimeoutMS=5000)
        self.mongo.admin.command('ping')
        self.database_name = f'ats_l1_test_{uuid.uuid4().hex}'
        self.database = self.mongo[self.database_name]

    def tearDown(self):
        self.mongo.drop_database(self.database_name)
        self.mongo.close()

    def test_initializes_empty_database_and_optional_obs_collections(self):
        client.initialize_database(self.database)

        self.assertEqual(
            set(self.database.list_collection_names()),
            set(client.CORE_COLLECTIONS),
        )
        self.assertTrue(
            self.database['users'].index_information()['username_1']['unique']
        )
        self.assertTrue(
            self.database['imagememe'].index_information()[
                'user_id_1_request_id_1'
            ]['unique']
        )
        self.assertEqual(self.database['users'].count_documents({}), 0)
        self.assertTrue(
            set(client.OPTIONAL_OBS_COLLECTIONS).isdisjoint(
                self.database.list_collection_names()
            )
        )

        client.initialize_optional_collections(self.database)

        self.assertTrue(
            set(client.OPTIONAL_OBS_COLLECTIONS).issubset(
                self.database.list_collection_names()
            )
        )
        self.assertTrue(
            self.database['obs_reward_jobs'].index_information()[
                'user_id_1_request_id_1'
            ]['unique']
        )

    def test_preserves_existing_records_and_is_idempotent(self):
        user_id = ObjectId()
        asset_id = ObjectId()
        self.database['users'].insert_one({
            '_id': user_id,
            'username': 'isolated-test-user',
            'points': 321,
        })
        self.database['settings'].insert_one({
            '_id': 'stream_points',
            'streaming': True,
            'points_per_interval': 700,
            'interval_seconds': 45,
            'custom_setting': 'preserve',
        })
        self.database['pricing'].insert_one({
            '_id': 'point_pricing',
            'custom_price': 17,
        })
        self.database['point_transactions'].insert_one({
            'user_id': user_id,
            'request_id': 'existing-transaction',
            'amount': -5,
        })
        self.database['asset_ownership'].insert_one({
            'user_id': user_id,
            'asset_type': 'sound',
            'asset_id': asset_id,
        })
        favorites = self.database['sound_favorites']
        favorites.create_index(
            [('user_id', 1), ('asset_id', 1)],
            name='user_id_1_asset_id_1',
            unique=True,
        )
        favorites.insert_one({
            'user_id': user_id,
            'asset_id': asset_id,
        })

        client.initialize_database(self.database)
        first_indexes = {
            name: self.database[name].index_information()
            for name in client.CORE_COLLECTIONS
        }
        client.initialize_database(self.database)

        self.assertEqual(
            self.database['users'].find_one({'_id': user_id})['points'],
            321,
        )
        self.assertEqual(
            self.database['settings'].find_one({'_id': 'stream_points'}),
            {
                '_id': 'stream_points',
                'streaming': True,
                'points_per_interval': 700,
                'interval_seconds': 45,
                'custom_setting': 'preserve',
            },
        )
        self.assertEqual(
            self.database['pricing'].find_one({'_id': 'point_pricing'})[
                'custom_price'
            ],
            17,
        )
        self.assertEqual(self.database['point_transactions'].count_documents({}), 1)
        self.assertEqual(self.database['asset_ownership'].count_documents({}), 1)
        self.assertEqual(
            favorites.find_one({'user_id': user_id})['asset_type'],
            'sound',
        )
        self.assertNotIn('user_id_1_asset_id_1', favorites.index_information())
        self.assertEqual(
            first_indexes,
            {
                name: self.database[name].index_information()
                for name in client.CORE_COLLECTIONS
            },
        )

    def test_migrates_legacy_collection_without_losing_records(self):
        legacy_record = {'user': 'legacy', 'timestamp': 'preserve'}
        self.database['normalmeme'].insert_one(legacy_record)

        client.initialize_database(self.database)

        self.assertNotIn('normalmeme', self.database.list_collection_names())
        self.assertEqual(
            self.database['imagememe'].find_one(
                {'user': 'legacy'},
                {'_id': 0},
            ),
            {'user': 'legacy', 'timestamp': 'preserve'},
        )

    def test_refuses_to_merge_legacy_and_renamed_collections(self):
        self.database['normalmeme'].insert_one({'marker': 'legacy'})
        self.database['imagememe'].insert_one({'marker': 'current'})

        with self.assertRaisesRegex(RuntimeError, 'Both .normalmeme. and .imagememe.'):
            client.initialize_database(self.database)

        self.assertEqual(self.database['normalmeme'].count_documents({}), 1)
        self.assertEqual(self.database['imagememe'].count_documents({}), 1)

    def test_reports_unavailable_mongodb_without_connection_details(self):
        database = MagicMock()
        database.name = 'isolated_unavailable_test'
        database.client.admin.command.side_effect = ServerSelectionTimeoutError(
            'secret-free test failure'
        )

        with self.assertRaisesRegex(
            RuntimeError,
            r'MongoDB bootstrap failed for database isolated_unavailable_test',
        ) as error:
            client.initialize_database(database)

        self.assertNotIn('mongodb://', str(error.exception))

    def test_uses_configured_mongodb_uri_and_database(self):
        uri = 'mongodb://isolated-test.invalid:27017/'
        fake_client = MagicMock()

        with (
            patch.dict(os.environ, {
                'ATS_MONGODB_URI': uri,
                'ATS_MONGODB_DATABASE': 'isolated_test_database',
            }),
            patch.dict(client._mongo_clients, {}, clear=True),
            patch.object(client, 'MongoClient', return_value=fake_client) as factory,
        ):
            client.get_database()

        factory.assert_called_once_with(uri)
        fake_client.__getitem__.assert_called_once_with(
            'isolated_test_database',
        )

    def test_uses_mongodb_uri_file_before_configured_uri(self):
        uri = 'mongodb://secret-file.invalid:27017/'
        fake_client = MagicMock()

        with tempfile.TemporaryDirectory() as temp_dir:
            uri_path = Path(temp_dir) / 'mongodb-uri'
            uri_path.write_text(uri + '\n', encoding='utf-8')
            with (
                patch.dict(os.environ, {
                    'ATS_MONGODB_URI': 'mongodb://ignored.invalid:27017/',
                    'ATS_MONGODB_URI_FILE': str(uri_path),
                    'ATS_MONGODB_DATABASE': 'shared_test_database',
                }),
                patch.dict(client._mongo_clients, {}, clear=True),
                patch.object(
                    client,
                    'MongoClient',
                    return_value=fake_client,
                ) as factory,
            ):
                client.get_database()

        factory.assert_called_once_with(uri)
        fake_client.__getitem__.assert_called_once_with(
            'shared_test_database',
        )

    def test_default_theme_registration_preserves_existing_colors(self):
        theme_id = 'isolated-default-theme'
        themes = self.database['themes']
        themes.insert_one({
            '_id': theme_id,
            'primary_color': '#123456',
            'panel_color': '#234567',
            'accent_color': '#345678',
        })

        with (
            patch.object(routes, 'colthemes', themes),
            patch.object(routes, 'DEFAULT_THEMES', ({
                '_id': theme_id,
                'primary_color': '#000000',
                'panel_color': '#111111',
                'accent_color': '#222222',
            },)),
            patch.object(routes, 'sync_theme_price_fields'),
            patch.object(routes, 'load_point_pricing', return_value={}),
        ):
            routes.register_default_themes()
            routes.register_default_themes()

        theme = themes.find_one({'_id': theme_id})
        self.assertEqual(theme['primary_color'], '#123456')
        self.assertEqual(theme['panel_color'], '#234567')
        self.assertEqual(theme['accent_color'], '#345678')

    def test_default_theme_registration_seeds_only_streamerling(self):
        themes = self.database['themes']
        with (
            patch.object(routes, 'colthemes', themes),
            patch.object(routes, 'sync_theme_price_fields'),
            patch.object(routes, 'load_point_pricing', return_value={}),
        ):
            routes.register_default_themes()

        seeded_themes = list(themes.find({}))
        self.assertEqual(len(seeded_themes), 1)
        self.assertEqual(seeded_themes[0]['name'], 'Streamerling')
        self.assertTrue(seeded_themes[0]['is_standard'])

    def test_startup_stream_state_is_off_and_preserves_configuration(self):
        settings = self.database['settings']
        settings.insert_one({
            '_id': 'stream_points',
            'streaming': True,
            'points_per_interval': 900,
            'interval_seconds': 45,
            'custom_setting': 'preserve',
            'stream_started_at': 'active-session',
            'active_points_per_interval': 100,
            'active_interval_seconds': 60,
        })

        with patch.object(routes, 'colsettings', settings):
            routes.reset_stream_points_state()

        stream_state = settings.find_one({'_id': 'stream_points'})
        self.assertFalse(stream_state['streaming'])
        self.assertEqual(stream_state['points_per_interval'], 900)
        self.assertEqual(stream_state['interval_seconds'], 45)
        self.assertEqual(stream_state['custom_setting'], 'preserve')
        self.assertNotIn('stream_started_at', stream_state)
        self.assertNotIn('active_points_per_interval', stream_state)
        self.assertNotIn('active_interval_seconds', stream_state)

        settings.delete_one({'_id': 'stream_points'})
        with patch.object(routes, 'colsettings', settings):
            routes.reset_stream_points_state()

        stream_state = settings.find_one({'_id': 'stream_points'})
        self.assertFalse(stream_state['streaming'])
        self.assertEqual(
            stream_state['points_per_interval'],
            routes.DEFAULT_STREAM_POINTS,
        )
        self.assertEqual(
            stream_state['interval_seconds'],
            routes.DEFAULT_STREAM_INTERVAL_SECONDS,
        )


if __name__ == '__main__':
    unittest.main()
