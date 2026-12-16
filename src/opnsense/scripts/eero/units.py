#!/usr/local/bin/python3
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

"""Change eero units and clients, through configd. The only changes the plugin makes to eero:

  units.py rename <unit id> <name> [user]   set the unit's location (the name the eero app shows)
  units.py reboot <unit id>|all [user]      reboot one unit, or every unit in the network
  units.py update [user]                    install the waiting firmware update (every unit restarts)
  units.py pause <mac> on|off [user]        pause or resume a client's internet (it stays on the Wi-Fi)
  units.py guest on|off <name> <password> [user]
                                            the guest network: on or off, its Wi-Fi name, its password (empty:
                                            keep it). Only what differs from the cache is sent; the name and
                                            password go before turning it on
  units.py guestpassword [user]             the guest network's password, for the page to show (never cached)

Always prints one JSON object ({"result": "ok"} or {"result": "failed", "message": ...}) and exits 0 with
nothing on stderr, like login.py. One call to eero per change, with the session eerod uses. Each request is
logged to syslog with the GUI user who made it (passed by the controller). After a rename the cached unit list
gets the new name at once, so the page shows it before eerod's next poll; after a pause, the cached client list
says paused.
"""

import json
import os
import re
import sys
import syslog
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib import client as api                  # noqa: E402
from lib import privs                          # noqa: E402
from lib.history import UNIT_ID, readable, unit_id  # noqa: E402
from lib.session import DIR, SessionStore      # noqa: E402
from lib.store import Store                    # noqa: E402

MAX_NAME = 40
MAC = re.compile(r'^[0-9a-f]{2}(:[0-9a-f]{2}){5}$')


def failed(message):
    return {'result': 'failed', 'message': message}


def explain(e, refused, gone='eero does not know this unit (any more).'):
    if isinstance(e, api.SessionInvalid):
        return 'Not signed in to eero. Sign in on the Settings tab and try again.'
    if isinstance(e, api.RateLimited):
        return 'eero is limiting requests. Wait a few minutes and try again.'
    if isinstance(e, api.TransportError):
        return 'Could not reach eero. Check the router\'s internet connection and try again.'
    if isinstance(e, api.NotAvailable):
        return gone
    return '%s (%s).' % (refused, e.code)


def syslog_line(text):
    syslog.openlog('eero', facility=syslog.LOG_DAEMON)
    syslog.syslog(syslog.LOG_NOTICE, text)


def _unit(units, uid):
    units = [u for u in units or [] if isinstance(u, dict)]
    return next((u for u in units if unit_id(u.get('url')) == uid), None)


def _signed_in(client, sessions):
    token = sessions.load()
    if not token:
        return False
    client.token = token
    return True


def rename(client, sessions, store, uid, name, user='', log=syslog_line):
    name = ' '.join((name or '').split())
    if not UNIT_ID.match(uid or ''):
        return failed('Unknown unit.')
    if not name or len(name) > MAX_NAME or not readable(name):
        return failed('Enter a name of 1 to %d characters.' % MAX_NAME)
    unit = _unit(store.get('units')[1], uid)
    if unit is None:
        return failed('eero does not know this unit.')
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    old = unit.get('location')
    try:
        client.set_location(unit['url'], name)
    except api.EeroError as e:
        log('rename of unit "%s" to "%s" by %s failed: %s' % (old, name, user or '?', e.code))
        return failed(explain(e, 'eero refused the new name'))
    log('unit "%s" renamed to "%s" by %s' % (old, name, user or '?'))
    # the new name in the cache now (eerod's next poll replaces the whole list anyway), also where other
    # units name it as the one they hang off (wireless_upstream_node.name is the upstream's location). The
    # list is read again: eerod may have saved a newer one while eero answered.
    fetched, units = store.get('units')
    unit = _unit(units, uid)
    if unit is not None:
        unit['location'] = name
        for u in units:
            up = u.get('wireless_upstream_node') if isinstance(u, dict) else None
            if isinstance(up, dict) and old and up.get('name') == old:
                up['name'] = name
        store.put('units', units, fetched or int(time.time()))
    return {'result': 'ok', 'name': name}


def reboot(client, sessions, store, target, user='', log=syslog_line):
    """Reboot one unit (target = its id) or the whole network (target = 'all')."""
    if target == 'all':
        net = store.state().get('network') or {}
        if not net.get('url'):
            return failed('No eero network yet. Sign in on the Settings tab first.')
        path, what = net['url'].rstrip('/') + '/reboot', 'every unit in "%s"' % (net.get('name') or 'the network')
    else:
        if not UNIT_ID.match(target or ''):
            return failed('Unknown unit.')
        unit = _unit(store.get('units')[1], target)
        if unit is None:
            return failed('eero does not know this unit.')
        path = (unit.get('resources') or {}).get('reboot') or unit['url'].rstrip('/') + '/reboot'
        what = 'unit "%s"' % unit.get('location')
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    try:
        client.reboot(path)
    except api.EeroError as e:
        log('reboot of %s by %s failed: %s' % (what, user or '?', e.code))
        return failed(explain(e, 'eero refused the reboot'))
    log('reboot of %s requested by %s' % (what, user or '?'))
    return {'result': 'ok'}


def update(client, sessions, store, user='', log=syslog_line):
    """Install the firmware update eero has waiting, if the cached network says there is one it can install now."""
    net = store.get('network')[1]
    if not isinstance(net, dict) or not net.get('url'):
        return failed('No eero network yet. Sign in on the Settings tab first.')
    updates = net.get('updates') or {}
    if not updates.get('has_update'):
        return failed('No update is waiting.')
    if updates.get('update_status'):
        return failed('An update is already in progress.')
    asked = store.state().get('update_requested')
    if isinstance(asked, (int, float)) and time.time() - asked < api.UPDATE_WAIT:
        return failed('The update was asked for %d minutes ago. eero is installing it.' % ((time.time() - asked) // 60))
    if not updates.get('can_update_now'):
        return failed('eero says this update can\'t be installed now.')
    path = (net.get('resources') or {}).get('updates') or net['url'].rstrip('/') + '/updates'
    version = updates.get('update_to_firmware') or updates.get('target_firmware') or 'the update'
    what = '%s on every unit in "%s"' % (version, net.get('name') or 'the network')
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    try:
        client.install_update(path)
    except api.EeroError as e:
        log('update to %s by %s failed: %s' % (what, user or '?', e.code))
        return failed(explain(e, 'eero refused the update'))
    store.set_state(update_requested=int(time.time()))     # no second request while eero still says one is waiting
    log('update to %s requested by %s' % (what, user or '?'))
    return {'result': 'ok'}


def _client(clients, mac):
    return next((c for c in clients or [] if isinstance(c, dict) and (c.get('mac') or '').lower() == mac), None)


def pause(client, sessions, store, mac, on, user='', log=syslog_line):
    """Pause (on = 'on') or resume (on = 'off') a client's internet. It stays connected to its unit."""
    mac = (mac or '').lower()
    if not MAC.match(mac) or on not in ('on', 'off'):
        return failed('Unknown client.')
    paused = on == 'on'
    known = _client(store.get('clients')[1], mac)
    if known is None or not known.get('url'):
        return failed('eero does not know this client.')
    what = '"%s" (%s)' % (known.get('nickname') or known.get('display_name') or known.get('hostname') or mac, mac)
    verb = 'pause' if paused else 'resume'
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    try:
        answer = client.set_paused(known['url'], paused)
    except api.EeroError as e:
        log('%s of %s by %s failed: %s' % (verb, what, user or '?', e.code))
        return failed(explain(e, 'eero refused to %s it' % verb, 'eero does not know this client (any more).'))
    # eero answers with the client; if it says otherwise, the change did not take (as on the 2.2 API)
    if isinstance(answer, dict) and isinstance(answer.get('paused'), bool) and answer['paused'] != paused:
        log('%s of %s by %s: eero accepted it but did not change it' % (verb, what, user or '?'))
        return failed('eero accepted the request but did not %s it. Try again, or use the eero app.' % verb)
    log('%s %s by %s' % (what, 'paused' if paused else 'resumed', user or '?'))
    fetched, clients = store.get('clients')         # read again: eerod may have saved a newer list meanwhile
    known = _client(clients, mac)
    if known is not None:
        known['paused'] = paused
        store.put('clients', clients, fetched or int(time.time()))
    return {'result': 'ok', 'paused': paused}


MAX_SSID = 32          # bytes (802.11)


def guest_name_ok(name):
    return bool(name) and len(name.encode('utf-8')) <= MAX_SSID and readable(name) is not None


def guest_password_ok(password):
    """A WPA passphrase: 8 to 63 printable ASCII characters."""
    return 8 <= len(password) <= 63 and all(' ' <= ch <= '~' for ch in password)


def _guest(store):
    """(fetched, network doc, its guest_network) from the cache, or Nones."""
    fetched, net = store.get('network')
    g = net.get('guest_network') if isinstance(net, dict) else None
    return (fetched, net, g) if isinstance(g, dict) and g.get('url') else (None, None, None)


def guest(client, sessions, store, on, name, password, user='', log=syslog_line):
    """Set the guest network: on ('on') or off ('off'), its Wi-Fi name, and its password (empty: keep it). Only what
    differs from the cached network goes to eero, one call each. Turning it on goes last, so it never comes up with
    the old name or password; turning it off goes first. If a call fails, the ones before it stand: the message says
    which."""
    name = (name or '').strip()
    password = password or ''
    if on not in ('on', 'off'):
        return failed('Unknown setting.')
    if not guest_name_ok(name):
        return failed('Enter a Wi-Fi name of 1 to %d characters.' % MAX_SSID)
    if password and not guest_password_ok(password):
        return failed('The password must be 8 to 63 characters: letters, digits, spaces and punctuation, no accents.')
    _, net, g = _guest(store)
    if g is None:
        return failed('No eero network yet. Sign in on the Settings tab first.')
    want = on == 'on'
    steps = []                                  # (what it did, call)
    if not want and g.get('enabled'):
        steps.append(('turned off', lambda: client.set_guest(g['url'], enabled=False)))
    if name != g.get('name'):
        steps.append(('renamed "%s"' % name, lambda: client.set_guest(g['url'], name=name)))
    if password:
        steps.append(('password changed', lambda: client.set_guest_password(g['url'], password)))
    if want and not g.get('enabled'):
        steps.append(('turned on', lambda: client.set_guest(g['url'], enabled=True)))
    if not steps:
        return {'result': 'ok', 'changed': False}
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    label = 'guest network "%s"' % (g.get('name') or '?')
    done = []
    for what, call in steps:
        try:
            call()
        except api.EeroError as e:
            log('%s by %s: %s failed: %s' % (label, user or '?', what.split(' "')[0], e.code))
            message = explain(e, 'eero refused the change', 'eero does not know this guest network (any more).')
            if done:
                message = 'Done: %s. Then: %s' % (', '.join(done), message)
            _patch_guest(store, done, name, want)
            return failed(message)
        done.append(what)
    log('%s %s by %s' % (label, ', '.join(done), user or '?'))
    _patch_guest(store, done, name, want)
    return {'result': 'ok', 'changed': True}


def _patch_guest(store, done, name, want):
    """The cached network says what eero now has (eerod's next poll replaces it anyway); read again, as eerod may
    have saved a newer one meanwhile."""
    fetched, net, g = _guest(store)
    if g is None or not done:
        return
    for what in done:
        if what.startswith('renamed'):
            g['name'] = name
        elif what in ('turned on', 'turned off'):
            g['enabled'] = want
    store.put('network', net, fetched or int(time.time()))


def guest_password(client, sessions, store, user='', log=syslog_line):
    """The guest network's password, asked of eero for a user who wants to see it (or its QR code). Never cached;
    logged as shown, without the password."""
    _, net, g = _guest(store)
    if g is None:
        return failed('No eero network yet. Sign in on the Settings tab first.')
    if not _signed_in(client, sessions):
        return failed(explain(api.SessionInvalid('no session'), ''))
    try:
        password = client.guest_password(g['url'])
    except api.EeroError as e:
        log('guest network password for %s failed: %s' % (user or '?', e.code))
        return failed(explain(e, 'eero refused', 'eero does not know this guest network (any more).'))
    log('guest network "%s" password shown to %s' % (g.get('name') or '?', user or '?'))
    return {'result': 'ok', 'password': password, 'name': g.get('name') or ''}


def main(argv):
    what = argv[1] if len(argv) > 1 else ''
    args = argv[2:] + [''] * 4
    transport = None
    try:
        transport = api.RequestsTransport()
        client = api.Client(transport)
        if what == 'rename':
            with Store() as store:
                result = rename(client, SessionStore(), store, args[0], args[1], args[2])
        elif what == 'reboot':
            with Store() as store:
                result = reboot(client, SessionStore(), store, args[0], args[1])
        elif what == 'update':
            with Store() as store:
                result = update(client, SessionStore(), store, args[0])
        elif what == 'pause':
            with Store() as store:
                result = pause(client, SessionStore(), store, args[0], args[1], args[2])
        elif what == 'guest':
            with Store() as store:
                result = guest(client, SessionStore(), store, args[0], args[1], args[2], args[3])
        elif what == 'guestpassword':
            with Store() as store:
                result = guest_password(client, SessionStore(), store, args[0])
        else:
            result = failed('unknown action')
    except Exception as e:                          # never a traceback: configd would log it
        result = failed('Internal error (%s).' % type(e).__name__)
    finally:
        if transport is not None:
            transport.close()
    print(json.dumps(result))


if __name__ == '__main__':
    sys.stderr = open(os.devnull, 'w')              # warnings too would reach configd's log
    privs.drop(DIR)
    main(sys.argv)
