# Tests for the instance seam (single-instance protection).
#
# The seam owns three kernel-object operations: acquiring a named mutex
# ("am I the first WhisperTrad on this machine?"), signalling a named event
# ("ping the live instance") and running a callback when that event fires.
# Names are constructor parameters, so every test run uses unique names and
# never collides with a real running app or with other tests.
import os
import threading
import unittest
import uuid

import instance


def unique_names():
    tag = uuid.uuid4().hex[:12]
    return (
        "Global\\WhisperTradTest.%s.Mutex" % tag,
        "Global\\WhisperTradTest.%s.Event" % tag,
    )


def acquire_on_thread(guard):
    """acquire() as a duplicate launch would run it: on its own thread.

    Windows mutex ownership is thread-scoped (a re-entrant wait on the same
    thread succeeds), so the second contender must be a second thread to
    stand in for a second process.
    """
    result = {}

    def run():
        result["owns"] = guard.acquire()

    t = threading.Thread(target=run)
    t.start()
    t.join(5)
    return result["owns"]


class InstanceSeamTest(unittest.TestCase):
    """Ticket 01: acquire / signal / callback against real named kernels
    objects, with unique injected names per run and no desktop interaction."""

    def setUp(self):
        self.mutex_name, self.event_name = unique_names()
        self.addCleanup(self._cleanup_handles)

    def _cleanup_handles(self):
        pass

    def test_first_acquire_owns_and_second_reports_running(self):
        first = instance.SingleInstance(self.mutex_name, self.event_name)
        second = instance.SingleInstance(self.mutex_name, self.event_name)
        try:
            self.assertTrue(first.acquire())
            # a second acquire (another launch's thread) does not take ownership
            self.assertFalse(acquire_on_thread(second))
        finally:
            first.release()
            second.release()

    def test_signal_fires_the_owner_registered_callback(self):
        owner = instance.SingleInstance(self.mutex_name, self.event_name)
        pinger = instance.SingleInstance(self.mutex_name, self.event_name)
        try:
            self.assertTrue(owner.acquire())
            fired = threading.Event()
            owner.on_signal(fired.set)
            # the live instance answers the ping through the same seam
            pinger.signal_alive()
            self.assertTrue(fired.wait(5), "owner callback must fire on ping")
        finally:
            owner.release()

    def test_release_lets_a_fresh_acquire_succeed(self):
        first = instance.SingleInstance(self.mutex_name, self.event_name)
        self.assertTrue(first.acquire())
        first.release()  # simulates process death: no stale lock

        fresh = instance.SingleInstance(self.mutex_name, self.event_name)
        try:
            self.assertTrue(fresh.acquire(),
                            "a released/abandoned lock must be acquirable")
        finally:
            fresh.release()

    def test_abandoned_mutex_is_acquirable_without_stale_lock(self):
        # A dead owner's mutex handle is closed by the OS; a fresh acquire
        # must succeed as if nothing happened (WAIT_ABANDONED counts as ours).
        dead = instance.SingleInstance(self.mutex_name, self.event_name)
        self.assertTrue(dead.acquire())
        dead.abandon()  # drop the handle WITHOUT ReleaseMutex (crash simulation)

        fresh = instance.SingleInstance(self.mutex_name, self.event_name)
        try:
            self.assertTrue(fresh.acquire())
        finally:
            fresh.release()

    def test_repeated_pings_each_fire_the_callback(self):
        owner = instance.SingleInstance(self.mutex_name, self.event_name)
        pinger = instance.SingleInstance(self.mutex_name, self.event_name)
        try:
            self.assertTrue(owner.acquire())
            hits = []
            got = threading.Event()

            def record():
                hits.append(1)
                if len(hits) >= 2:
                    got.set()

            owner.on_signal(record)
            pinger.signal_alive()
            pinger.signal_alive()
            self.assertTrue(got.wait(5), "both pings must reach the callback")
        finally:
            owner.release()

    def test_operations_are_idempotent_safe_after_release(self):
        guard = instance.SingleInstance(self.mutex_name, self.event_name)
        guard.acquire()
        guard.release()
        guard.release()  # double release must not raise
        self.assertFalse(guard.owns)


if __name__ == "__main__":
    unittest.main()
