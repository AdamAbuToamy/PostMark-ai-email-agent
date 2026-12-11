"""Host recovery decisions; network/provider availability is not process health."""
from dataclasses import dataclass


@dataclass
class RecoveryPolicy:
    unavailable_since: float|None=None
    startup_grace: float=180
    worker_grace: float=600
    cold_start_grace: float=600
    observed_healthy: bool=False

    def restart_required(self,now,started,report):
        if report is None:
            if self.unavailable_since is None:self.unavailable_since=now
            grace=self.startup_grace if self.observed_healthy else self.cold_start_grace
            return now-max(started,self.unavailable_since)>=grace
        self.unavailable_since=None
        self.observed_healthy=True
        # Idle, offline and quota waits are healthy when their loop still ticks.
        workers=report.get('workers',{})
        providers=[w for name,w in workers.items() if name.startswith('provider:')]
        if not providers:return now-started>=self.worker_grace
        return all(now-w.get('heartbeat_at',started)>=self.worker_grace for w in providers)
