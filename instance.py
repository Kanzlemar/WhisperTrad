# instance.py - single-instance protection for the app.
#
# The launcher used to kill every running WhisperTrad before starting a new
# one, so a double-double-click murdered an in-flight model warmup. This
# module moves the ownership question into the app: the first process takes a
# named mutex; any later process detects the live owner, pings it through a
# named event and exits. Both names are constructor parameters (tests use
# unique per-run names); the app-level defaults live in the Global\\ kernel
# namespace so even two Windows sessions cannot run two apps against one
# settings.json.
import ctypes
import ctypes.wintypes as wt
import threading

KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

MUTEX_ALL_ACCESS = 0x1F0001
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102
INFINITE = 0xFFFFFFFF
_PING_MAX = 0x7FFFFFFF

DEFAULT_MUTEX_NAME = "Global\\WhisperTrad.SingleInstance.Mutex"
DEFAULT_EVENT_NAME = "Global\\WhisperTrad.Ping.Event"

KERNEL32.CreateMutexW.restype = wt.HANDLE
KERNEL32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
KERNEL32.CreateSemaphoreW.restype = wt.HANDLE
KERNEL32.CreateSemaphoreW.argtypes = [wt.LPVOID, wt.LONG, wt.LONG, wt.LPCWSTR]
KERNEL32.ReleaseSemaphore.restype = wt.BOOL
KERNEL32.ReleaseSemaphore.argtypes = [wt.HANDLE, wt.LONG, ctypes.POINTER(wt.LONG)]
KERNEL32.WaitForSingleObject.restype = wt.DWORD
KERNEL32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
KERNEL32.ReleaseMutex.restype = wt.BOOL
KERNEL32.ReleaseMutex.argtypes = [wt.HANDLE]
KERNEL32.CloseHandle.restype = wt.BOOL
KERNEL32.CloseHandle.argtypes = [wt.HANDLE]


class SingleInstance:
    """Owns the named-mutex + alive-event pair for one process.

    acquire() answers "am I first?" against the mutex (an abandoned mutex --
    its previous owner died -- counts as acquirable: a crash leaves no stale
    lock). signal_alive() pings the live owner; on_signal() registers the
    owner's callback, run on a daemon thread per ping. release() gives the
    ownership back immediately (the OS also reclaims it when the process
    dies).
    """

    def __init__(self, mutex_name=DEFAULT_MUTEX_NAME,
                 event_name=DEFAULT_EVENT_NAME):
        self.mutex_name = mutex_name
        self.event_name = event_name
        self._mutex = None
        self._ping = None
        self._listener = None
        self.owns = False

    def acquire(self):
        """Take ownership of the mutex. False means someone else is running.

        Create-then-wait-zero handles every case: fresh object -> acquired;
        existing but unowned (previous process died) -> WAIT_ABANDONED,
        acquired; existing and owned -> WAIT_TIMEOUT, not ours.
        """
        handle = KERNEL32.CreateMutexW(None, False, self.mutex_name)
        if not handle:
            return False
        wait = KERNEL32.WaitForSingleObject(handle, 0)
        if wait in (WAIT_OBJECT_0, WAIT_ABANDONED):
            self._mutex = handle
            self.owns = True
            return True
        KERNEL32.CloseHandle(handle)
        return False

    def signal_alive(self):
        """Ping the live instance: add one count to its named semaphore."""
        if self._ping is None:
            self._ping = KERNEL32.CreateSemaphoreW(None, 0, _PING_MAX,
                                                   self.event_name)
        KERNEL32.ReleaseSemaphore(self._ping, 1, None)

    def on_signal(self, callback):
        """Run ``callback`` once per ping (daemon thread).

        A named semaphore carries the pings: every ReleaseSemaphore(1) is
        counted and consumed by exactly one wait, so repeated pings each
        fire the callback (an auto-reset event would coalesce them) and
        pings arriving before registration wait in the count instead of
        being lost.
        """
        if self._ping is None:
            self._ping = KERNEL32.CreateSemaphoreW(None, 0, _PING_MAX,
                                                   self.event_name)
        self._listener = threading.Thread(
            target=self._listen, args=(callback,), daemon=True,
            name="whispertrad-instance-listener")
        self._listener.start()

    def _listen(self, callback):
        while True:
            wait = KERNEL32.WaitForSingleObject(self._ping, INFINITE)
            if wait != WAIT_OBJECT_0:
                return
            try:
                callback()
            except Exception:
                pass

    def release(self):
        """Drop ownership (idempotent)."""
        if self._mutex:
            KERNEL32.ReleaseMutex(self._mutex)
            KERNEL32.CloseHandle(self._mutex)
            self._mutex = None
        self.owns = False

    def abandon(self):
        """Simulate a crash for tests: drop the handle WITHOUT ReleaseMutex."""
        if self._mutex:
            KERNEL32.CloseHandle(self._mutex)
            self._mutex = None
        self.owns = False


def acquire(mutex_name=DEFAULT_MUTEX_NAME, event_name=DEFAULT_EVENT_NAME):
    """Convenience wrapper: the process-wide guard, already owned or None."""
    guard = SingleInstance(mutex_name, event_name)
    return guard if guard.acquire() else None
