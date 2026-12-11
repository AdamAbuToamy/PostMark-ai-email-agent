"""Fair admission opportunities when accounts share provider capacity."""
from typing import Sequence


def account_pass(accounts: Sequence[str], ordinal: int) -> tuple[str, ...]:
    """Rotate the first account; callers still enforce consent and availability."""
    values=tuple(accounts)
    if not values:return ()
    first=ordinal % len(values)
    return values[first:]+values[:first]


class FairAccountOrder:
    """Advance on actual work, so cooldown/idle polling cannot alias priorities."""
    def __init__(self, accounts: Sequence[str]):
        self._accounts=tuple(accounts)
        self._next=0

    def order(self) -> tuple[str, ...]:
        return account_pass(self._accounts,self._next)

    def served(self, account: str) -> None:
        self._next=self._accounts.index(account)+1


async def provider_account_ready(automation, registry, account, provider):
    """Run consent/capacity SQLite reads without blocking HTTP's event loop."""
    import asyncio
    def check():
        if not automation.enabled(account):return False
        choices=registry.candidates(account)
        return any(m.provider==provider and registry.healthy(m.provider,m.model) for m in choices)
    return await asyncio.to_thread(check)


def batch_advanced(result, before, after):
    # Other lanes can advance the account revision while this lane is busy.
    # Their work must not turn a busy poll into this lane's immediate retry.
    if result.get('status')=='batch_in_progress':return False
    return after!=before or bool(result.get('accepted',0)) or bool(result.get('progress'))
