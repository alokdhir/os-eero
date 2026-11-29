# Copyright (C) 2026 Alok K. Dhir
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice,
#    this list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
# AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
# OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.

"""What eerod does each second: decide what is due, ask eero (gently), keep the answers and the history.

Everything is driven by step(now), so tests can run it with a made-up clock and a fake client.
"""
import random
import time

from . import client as api
from . import config
from .history import client_events, unit_events

# seconds between fetches of each kind, in the order they are fetched (see docs/API.md)
SCHEDULE = (('networks', 3600), ('units', 60), ('clients', 60), ('network', 300), ('speedtest', 3600),
            ('thread', 3600))
MAX_PER_MINUTE = 12          # all requests together
BACKOFF_MIN = 30
BACKOFF_MAX = 1800
SKIP_UNAVAILABLE = 86400     # a kind eero refuses (403/404) is not asked for again for a day
EVENT_GAP = 600              # a longer gap (the daemon was stopped): clients are closed at its start, reopened after
PRUNE_EVERY = 3600
NOTES_RETRY = 3600           # release notes that could not be read are asked for again after this


class Poller:
    def __init__(self, store, sessions, make_client, rand=random.random, keep_days=config.history_days):
        self.store = store
        self.keep_days = keep_days          # () -> days of history to keep (the setting, read at each prune)
        self.sessions = sessions
        self.make_client = make_client      # token -> api.Client
        self.rand = rand
        self.client = None
        self.token = None
        self.net = None
        self.last = {}                      # kind -> time of the last attempt that got an answer
        self.skip_until = {}
        self.sent = []                      # times of recent requests
        self.failures = 0
        self.backoff_until = 0
        self.pruned = 0
        self._said = None
        self._history_since = None
        self._ended = None                  # why eero ended the last session, shown until the next sign-in
        self.notes_url = None               # the waiting update's release notes (from the last network fetch)
        self._notes_have = None             # the url of the cached notes ('' for none), read from the store once

    # --- status

    def _status(self, status, message=None, **extra):
        values = dict(status=status, message=message, **extra)
        if values != self._said:                    # signed out, it would otherwise write every second
            self.store.set_state(**values)
            self._said = values

    # --- session

    def _session(self, now):
        """The current client, or None when signed out (then the status says so)."""
        token = self.sessions.load()
        if token != self.token:
            if self.token and not token:
                self.store.forget()         # signed out: also drops a snapshot a request in flight wrote back
            self.token, self.net, self.last, self.skip_until = token, None, {}, {}
            self.notes_url, self._notes_have = None, None
            self.failures, self.backoff_until = 0, 0
            self.client = self.make_client(token) if token else None
            if token:
                self._ended = None
                self._status('starting')
        if not token:
            self._status('needs_login', self._ended or 'Not signed in to eero')
        return self.client

    def _signed_out(self, e):
        if self.sessions.load() == self.token:      # not a session the user started while this request ran
            self.sessions.clear()
        self.store.forget()
        self.token, self.client, self.net = None, None, None
        self.notes_url, self._notes_have = None, None
        self._ended = 'eero ended the session (%s); sign in again' % e.code
        self._status('needs_login', self._ended)

    # --- pacing

    def _room(self, now):
        self.sent = [t for t in self.sent if now - t < 60]
        return len(self.sent) < MAX_PER_MINUTE

    def _back_off(self, now, retry_after=None):
        self.failures += 1
        delay = min(BACKOFF_MAX, BACKOFF_MIN * 2 ** (self.failures - 1))
        delay = delay * (0.8 + 0.4 * self.rand())           # jitter, so restarts don't line up
        if retry_after:
            delay = max(delay, retry_after)
        self.backoff_until = now + delay
        return int(self.backoff_until)

    # --- one fetch

    def _fetch(self, kind):
        c = self.client
        if kind == 'networks':
            nets = c.networks()
            return [{'url': n['url'], 'name': n.get('name')} for n in nets]
        if kind == 'network':
            return c.network(self.net['url'])
        return {'units': c.units, 'clients': c.clients, 'speedtest': c.speedtests,
                'thread': c.thread}[kind](self.net['url'])

    def _keep(self, kind, doc, now):
        if kind in ('units', 'clients'):
            prev_at, prev = self.store.get(kind)
            if prev is not None and prev_at is not None:
                if kind == 'units':                 # a unit's state now vs then; a reboot in between shows in its uptime
                    self.store.add_unit_events(unit_events(prev, doc, int(now)))
                elif now - prev_at <= EVENT_GAP:
                    self._mark_history_start(prev_at)
                    self.store.add_client_events(client_events(prev, doc, int(now)))
                else:                               # unknown where clients were meanwhile: not on their old unit
                    self._mark_history_start(prev_at)
                    self.store.add_client_events(client_events(prev, [], int(prev_at)) + client_events([], doc, int(now)))
        self.store.put(kind, doc, now)
        if kind == 'network':
            url = ((doc if isinstance(doc, dict) else {}).get('updates') or {}).get('manifest_resource')
            self.notes_url = url if isinstance(url, str) and url else None
        if kind == 'networks':
            if not doc:
                self.net = None
                self._status('error', 'This eero account has no network')
                return
            known = self.store.state().get('network') or {}
            if known.get('url') and known['url'] != doc[0]['url']:
                self.store.forget_history()                      # another account's network: start afresh,
                self.store.forget()                              # without its units and clients to compare with
                self.notes_url, self._notes_have = None, None
                self.store.put(kind, doc, now)
                self._history_since = None
            self.net = doc[0]                                    # one network per account for now
            self.store.set_state(network=self.net)

    def _unexpected(self, e, now):
        until = self._back_off(now)
        self._status('error', 'Unexpected answer from eero (%s)' % type(e).__name__, next_try=until)
        return 'error'

    def _mark_history_start(self, prev_at):
        """Remember when client history began (the first snapshot compared), once: the client page doesn't
        count time before it."""
        if self._history_since is None:
            self._history_since = self.store.state().get('history_since')
            if self._history_since is None:
                first = self.store.earliest_client_event()
                self._history_since = int(min(prev_at, first - 60) if first is not None else prev_at)
                self.store.set_state(history_since=self._history_since)

    def _due(self, now):
        for kind, every in SCHEDULE:
            if kind != 'networks' and self.net is None:
                continue
            if now < self.skip_until.get(kind, 0):
                continue
            if kind not in self.last or now - self.last[kind] >= every:
                return kind
        if self.notes_url and now >= self.skip_until.get('release_notes', 0):
            if self._notes_have is None:
                self._notes_have = (self.store.get('release_notes')[1] or {}).get('url') or ''
            if self.notes_url != self._notes_have:
                return 'release_notes'
        return None

    def _release_notes(self, now):
        """Fetch the waiting update's release notes, once per notes file. A public file, not the API: a
        failure doesn't touch the session or the pacing of eero polling, it is tried again later."""
        url = self.notes_url
        try:
            notes = self.client.release_notes(url)
        except Exception:
            self.skip_until['release_notes'] = now + NOTES_RETRY
            return 'release notes not available'
        self.store.put('release_notes', {'url': url, 'notes': notes}, now)
        self._notes_have = url
        return 'fetched release notes'

    def step(self, now=None):
        """Do at most one request. Returns what happened (for tests and the log)."""
        now = time.time() if now is None else now
        if now - self.pruned >= PRUNE_EVERY:
            self.store.prune(now, self.keep_days())
            self.pruned = now
        if self._session(now) is None:
            return 'signed out'
        if now < self.backoff_until:
            return 'backing off'
        kind = self._due(now)
        if kind is None:
            return 'idle'
        if not self._room(now):
            return 'pacing'
        self.sent.append(now)
        if kind == 'release_notes':
            return self._release_notes(now)
        try:
            doc = self._fetch(kind)
        except api.SessionInvalid as e:
            self._signed_out(e)
            return 'signed out by eero'
        except api.RateLimited as e:
            until = self._back_off(now, e.retry_after)
            self._status('rate_limited', 'eero asked us to slow down', next_try=until)
            return 'rate limited'
        except api.NotAvailable as e:
            self.skip_until[kind] = now + SKIP_UNAVAILABLE
            self.last[kind] = now
            if kind == 'networks':                  # nothing else can be read: say so, don't stay "starting"
                self._status('error', 'eero refused to list the networks of this account (%s)' % e.code,
                             next_try=int(self.skip_until[kind]))
            return '%s not available' % kind
        except (api.TransportError, api.LoginFailed) as e:
            until = self._back_off(now)
            self._status('error', 'Cannot reach eero (%s)' % e.code, next_try=until)
            return 'error'
        except Exception as e:                      # an answer in a shape we don't expect: back off, and say so
            return self._unexpected(e, now)
        self.last[kind] = now
        self.failures = 0
        try:
            self._keep(kind, doc, now)
        except Exception as e:
            return self._unexpected(e, now)
        if self.net is not None:
            self._status('ok', None, last_ok=int(now), next_try=None)
        return 'fetched %s' % kind
