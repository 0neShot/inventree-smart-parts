"""A batch runs to its end, and every server process knows how far it is."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone

from common.models import DataOutput
from part.models import Part

from inventree_smart_parts.batch import importer

from .test_create import CreateTestCase
from .test_import import add_part, found

JOBS = "inventree_smart_parts.batch.jobs"
ROW = "inventree_smart_parts.batch.importer._process_single_row"


class WorkerStopped(BaseException):
    """Stands for a worker that is stopped in the middle of a step."""


class BatchTest(CreateTestCase):
    def setUp(self):
        super().setUp()
        client = patch("inventree_smart_parts.api_clients.LCSCClient")
        self.search = client.start().return_value.search_by_mpn
        self.search.side_effect = found
        self.addCleanup(client.stop)

    def stop_worker_at(self, name):
        """Run the worker until it is stopped, then let the claim of the job end."""
        with patch(name, side_effect=WorkerStopped):
            with self.assertRaises(WorkerStopped):
                self.run_worker()
        self.change(busy_until=(timezone.now() - timedelta(seconds=1)).isoformat())

    def change(self, **state):
        job = DataOutput.objects.get()
        job.errors.update(state)
        job.save()

    def test_goes_on_in_steps(self):
        job_id = self.start("LM358", "NE555", "TL072")
        self.assertEqual(self.job(job_id)["status"], "pending")

        with patch(f"{JOBS}.STEP_SECONDS", 0):
            for processed in (1, 2):
                self.run_worker(steps=1)
                job = self.job(job_id)
                self.assertEqual(job["status"], "running")
                self.assertEqual(job["processed_rows"], processed)
                self.assertEqual(Part.objects.count(), processed)
            self.run_worker()

        job = self.job(job_id)
        self.assertEqual((job["status"], job["created"]), ("completed", 3))

    def test_goes_on_after_the_worker_was_stopped(self):
        add_part("NE555", "NE555")
        with patch(f"{JOBS}.STEP_SECONDS", 0):
            job_id = self.start("LM358", "NE555")
            self.run_worker(steps=1)
            self.stop_worker_at(ROW)
            self.run_worker(steps=1)
            self.run_worker()

        job = self.job(job_id)
        self.assertEqual((job["created"], job["skipped"], job["failed"]), (1, 1, 0))

    def test_gives_up_a_row_that_stops_the_worker_again(self):
        job_id = self.start("LM358", "NE555")
        self.stop_worker_at(ROW)
        self.stop_worker_at(ROW)
        self.run_worker()

        job = self.job(job_id)
        self.assertEqual((job["created"], job["failed"]), (1, 1))
        self.assertIn("took too long", job["errors"][0]["error"])

    def test_a_job_runs_only_once_at_a_time(self):
        job_id = self.start("LM358")
        self.change(busy_until=(timezone.now() + timedelta(seconds=60)).isoformat())
        self.run_worker()

        self.assertEqual(self.job(job_id)["status"], "running")
        self.assertFalse(Part.objects.exists())

    def test_deleted_job_stays_deleted(self):
        self.start("LM358", "NE555")

        def delete_job(*args):
            DataOutput.objects.all().delete()
            return importer.BatchRowResult()

        with patch(ROW, side_effect=delete_job) as row:
            self.run_worker()
        row.assert_called_once()
        self.assertFalse(DataOutput.objects.exists())

    def test_one_error_does_not_stop_the_batch(self):
        self.search.side_effect = lambda mpn: found(mpn) if mpn != "NE555" else None
        job_id = self.start("NE555", "LM358")
        self.run_worker()

        job = self.job(job_id)
        self.assertEqual(job["status"], "completed")
        self.assertEqual((job["created"], job["failed"]), (1, 1))
        self.assertEqual(job["errors"][0]["mpn"], "NE555")

    def test_says_when_it_waits_for_the_worker(self):
        job_id = self.start("LM358")
        self.assertFalse(self.job(job_id)["waiting"])
        self.change(updated_at=(timezone.now() - timedelta(minutes=1)).isoformat())
        self.assertTrue(self.job(job_id)["waiting"])

    def test_failed_start_leaves_no_job(self):
        with patch("InvenTree.tasks.offload_task", return_value=False):
            with self.assertRaises(RuntimeError):
                self.start("LM358")
        self.assertFalse(DataOutput.objects.exists())

    def test_jobs_of_others(self):
        job_id = self.start("LM358")
        other = get_user_model().objects.create_superuser("other", password="made-up")
        self.client.force_login(other)
        self.assertEqual(self.job(job_id)["job_id"], job_id)  # staff

        other.is_staff = False
        other.save()
        self.assertEqual(self.job(job_id), {"error": "Job not found"})
        self.assertEqual(self.job("abc"), {"error": "Job not found"})
