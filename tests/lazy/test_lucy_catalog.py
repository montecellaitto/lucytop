import os
import tempfile
import unittest
from unittest.mock import patch
import lucytop.lazy.catalog as catalog


class CatalogTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(lambda: __import__("lucytop.plane.journal",fromlist=["flush"]).flush(3))   # runs before the folder goes: queued journal entries land first
        env=patch.dict(os.environ,HOME=directory.name)
        env.start()
        self.addCleanup(env.stop)

    def test_sensitive_request_suppresses_related_content(self):
        rid="abcdef12"
        catalog.start(rid,"one","show password=hunter2")
        catalog.complete(rid,"answer",[("Finding","hunter2")],"hunter2")
        catalog.executed(rid,"echo hunter2","hunter2",0)
        catalog.advice(rid,"Planning","token=hunter2")
        with catalog.store() as db:
            self.assertNotIn("hunter2","".join(db.iterdump()))
        self.assertIn(catalog.OMIT,catalog.report([rid]))

    def test_pending_feedback_and_delete(self):
        rid="fedcba98"
        catalog.start(rid,"two","list services")
        catalog.advice(rid,"Checking services","Use launchctl")
        self.assertIn("Use launchctl",catalog.report(["advice"]))
        catalog.complete(rid,"draft",[("Check","services")],"launchctl list")
        self.assertNotIn("executed",catalog.report([rid]))
        catalog.executed(rid,"launchctl list | head","test",1)
        self.assertIn("executed  launchctl list | head",catalog.report([rid]))
        catalog.report(["delete",rid])
        self.assertNotIn("Use launchctl",catalog.report(["advice"]))
        self.assertNotIn(rid,catalog.report([]))
