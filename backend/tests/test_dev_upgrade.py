import json
import os
import sqlite3
import tempfile
import unittest

from app.core.serialize import settings_to_dict
from app.core.settings import Settings
from app.db import Store


class DevUpgradeTests(unittest.TestCase):
    def test_a_database_made_by_an_older_version_gets_the_new_columns(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "old.db")
        c = sqlite3.connect(path)
        settings = json.dumps(settings_to_dict(Settings())).replace("'", "''")
        c.executescript("""
            CREATE TABLE roles (id VARCHAR(32) PRIMARY KEY, title VARCHAR(200) NOT NULL, skills JSON NOT NULL, notes TEXT NOT NULL,
                                settings JSON NOT NULL, created_at FLOAT NOT NULL);
            INSERT INTO roles VALUES ('r1', 'Old role', '["python"]', '', '%s', 1.0);
            CREATE TABLE invitations (id VARCHAR(32) PRIMARY KEY, role_id VARCHAR(32) NOT NULL, candidate_name VARCHAR(200) NOT NULL,
                candidate_email VARCHAR(320) NOT NULL, slot_start FLOAT NOT NULL, expires_at FLOAT NOT NULL, extra_time_pct INTEGER NOT NULL,
                token_hash VARCHAR(64) NOT NULL, used BOOLEAN NOT NULL, session_id VARCHAR(32), created_at FLOAT NOT NULL);
        """ % settings)
        c.commit()
        c.close()
        store = Store("sqlite:///" + path, create_schema=True)
        cols = {r[1] for r in sqlite3.connect(path).execute("pragma table_info(roles)")}
        self.assertTrue({"level", "cluster"} <= cols)
        self.assertIn("skills", {r[1] for r in sqlite3.connect(path).execute("pragma table_info(invitations)")})
        role = store.get_role("r1")  # the old row reads with the defaults
        self.assertEqual((role["title"], role["level"], role["cluster"]), ("Old role", 3, ""))
        store.dispose()
        Store("sqlite:///" + path, create_schema=True).dispose()  # running it again changes nothing


if __name__ == "__main__":
    unittest.main()
