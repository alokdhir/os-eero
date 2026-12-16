{#
Copyright (C) 2026 Alok K. Dhir
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in the
   documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
#}

<style>
    /* fitGrid (see the script) makes the columns fill the grid exactly; Tabulator's min-width: 100% on this layout's
       table counts the vertical scrollbar in Safari, leaving the table that much wider than the grid */
    .tabulator[tabulator-layout=fitDataFill] .tabulator-tableholder .tabulator-table { min-width: 0; }
    .eero-bars { display: inline-flex; align-items: flex-end; gap: 2px; height: 14px; vertical-align: middle; }
    .eero-bars i { display: block; width: 4px; background: currentColor; border-radius: 1px; }
    .eero-bars i.off { opacity: 0.2; }
    .eero-updating { color: #2f7fd8; }                 /* the theme's text-info is a grey blue that reads as black in a dot */
    .eero-restarting { color: #9cc7f2; }               /* down, but only while it restarts for an update */
    /* the rename pencil, as in os-loupe: shown on hover (always on touch screens) */
    .eero-edit { color: #999; cursor: pointer; visibility: hidden; padding-left: 8px; }
    .tabulator-row:hover .eero-edit, #unit_title:hover .eero-edit { visibility: visible; }
    @media (hover: none) { .eero-edit { visibility: visible; } }
    .eero-edit:hover { color: #337ab7; }
    .eero-detail-title { font-size: 24px; margin: 8px 0 4px; }
    .eero-detail-title small { display: block; margin-top: 6px; font-size: 13px; }
    .eero-guest-card { text-align: center; }
    .eero-guest-label { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: #888; margin-top: 12px; }
    .eero-guest-value { font-size: 22px; margin-top: 2px; word-break: break-all; }
    .eero-guest-pw { font-family: Menlo, SFMono-Regular, Consolas, monospace; letter-spacing: .04em; }
    .eero-qr { margin: 18px 0 6px; }
    .eero-qr img { image-rendering: pixelated; }
</style>

<script>
    $(document).ready(function () {
{% if canSettings %}
        /* Settings (and its Apply) only for users with the "eero: settings and account" privilege */
        mapDataToFormUI({'frm_settings': '/api/eero/settings/get'}).done(function () {
            updateServiceControlUI('eero');
        });

        $('#reconfigureAct').SimpleActionButton({
            onPreAction: function () {
                const dfObj = new $.Deferred();
                /* as core does: a rejected setting must reject too, or Apply keeps spinning */
                saveFormToEndpoint('/api/eero/settings/set', 'frm_settings', function () { dfObj.resolve(); }, true,
                    function () { dfObj.reject(); });
                return dfObj;
            },
            onAction: function () {
                updateServiceControlUI('eero');
            }
        });
{% endif %}

        /* tabs <-> address: #units, #clients, #overview, #settings, the Units tab's #unit=<id>, and the Clients
           tab's views #moves and #client=<mac>. Apply only belongs to Settings. */
        let clientView = {view: 'list', mac: null};
        let unitView = null;                        /* a unit's id while its page is shown */
        /* the address is anyone's typing: a stray % or a quote must not stop the page */
        const decode = s => { try { return decodeURIComponent(s); } catch (e) { return ''; } };
        function tabOf(hash) {
            if (hash.startsWith('#unit=')) {
                unitView = decode(hash.slice(6));
                return '#units';
            }
            if (hash === '#units') {
                unitView = null;
            }
            if (hash === '#network') {
                return '#overview';                 /* the tab's old name */
            }
            if (hash.startsWith('#client=')) {
                clientView = {view: 'client', mac: decode(hash.slice(8)).toLowerCase()};
                return '#clients';
            }
            if (hash === '#moves') {
                clientView = {view: 'moves', mac: null};
                return '#clients';
            }
            if (hash === '#clients') {
                clientView = {view: 'list', mac: null};
            }
            return $('#maintabs a').filter((i, a) => a.getAttribute('href') === hash).length ? hash : '#units';
        }
        function show(hash) {
            const tab = tabOf(hash || '');
            $('.eero-apply').toggle(tab === '#settings');
            if ($('#maintabs li.active a').attr('href') === tab) {
                load(tab);                      /* already showing: no 'shown' event, so load the view here */
            } else {
                $('#maintabs a[href="' + tab + '"]').tab('show');
            }
        }
        $('#maintabs a[data-toggle="tab"]').on('shown.bs.tab', function (e) {
            const hash = window.location.hash;
            if (tabOf(hash) !== e.target.hash) {
                if (e.target.hash === '#clients') clientView = {view: 'list', mac: null};
                if (e.target.hash === '#units') unitView = null;
                history.replaceState(null, null, e.target.hash);
            }
            $('.eero-apply').toggle(e.target.hash === '#settings');
        });
        $(window).on('hashchange', function () { show(window.location.hash); });

        /* --- Devices, Clients, Network: all from eerod's cache. Grid cells are not escaped by the core grid's
           default formatter, so every column with eero- or device-supplied text uses one that escapes. */

        const dash = '<span class="text-muted">–</span>';
        const canRename = {{ canRename ? 'true' : 'false' }};
        const canReboot = {{ canReboot ? 'true' : 'false' }};
        const canSettings = {{ canSettings ? 'true' : 'false' }};
        const canPause = {{ canPause ? 'true' : 'false' }};
        const canGuest = {{ canGuest ? 'true' : 'false' }};
        const guestLabel = ' <span class="label label-info" title="{{ lang._('On the guest network') }}">{{ lang._('Guest') }}</span>';
        const pausedLabel = ' <span class="label label-warning" title="{{ lang._('Internet paused: it stays on the Wi-Fi, but reaches nothing outside the network') }}">{{ lang._('Paused') }}</span>';
        function renameButton(row) {
            return canRename ? '<i class="fa fa-pencil eero-edit" title="{{ lang._('Rename this unit') }}" data-id="' + esc(row.id)
                + '" data-name="' + esc(row.name) + '"></i>' : '';
        }
        /* a dot before the name, as in the status line: green online, blue updating (still serving), light blue
           restarting for an update, red offline */
        function unitLabel(row, name) {
            const [cls, tip] = row.updating
                ? (row.online ? ['eero-updating', '{{ lang._('Online, updating its firmware') }}'] : ['eero-restarting', '{{ lang._('Restarting for a firmware update') }}'])
                : (row.online ? ['text-success', '{{ lang._('Online') }}'] : ['text-danger', '{{ lang._('Offline') }}']);
            return '<i class="fa fa-circle ' + cls + '" title="' + tip + '"></i>&nbsp; ' + name
                + (row.primary ? ' <span class="text-muted">({{ lang._('primary') }})</span>' : '');
        }
        const formatters = {
            text: function (column, row) {
                const v = row[column.id];
                return v === null || v === undefined || v === '' ? dash : esc(v);
            },
            address: function (column, row) {
                /* where eero has no IPv4 for a client, the controller gives the router's (ip_router): greyed, so it
                   shows there is something to hover for */
                const v = formatters.text(column, row);
                return row.ip_router ? '<span class="text-muted" title="{{ lang._('From the router: eero does not report an address for this device') }}">' + v + '</span>' : v;
            },
            unit: function (column, row) {
                return unitLabel(row, '<a href="#unit=' + encodeURIComponent(plain(row.id)) + '">' + esc(row.name) + '</a>') + renameButton(row);
            },
            client: function (column, row) {
                /* icon: a Font Awesome class from Loupe (when installed); only fa-* class names are used */
                const icon = /^[a-z0-9 -]+$/.test(row.icon || '') ? '<i class="' + row.icon + ' fa-fw text-muted"></i> ' : '<i class="fa fa-fw"></i> ';
                const tip = row.mac + (row.private_mac ? ' {{ lang._('(private address)') }}' : '');
                return icon + '<a href="#client=' + encodeURIComponent(plain(row.mac)) + '" title="' + esc(tip) + '">' + esc(row.name) + '</a>'
                    + (row.guest ? guestLabel : '') + (row.paused ? pausedLabel : '');
            },
            bars: function (column, row) {
                /* a 0-5 rating from eero (mesh quality, client connection quality) as a signal meter: five
                   rising bars, filled ones coloured by level */
                const n = parseInt(row[column.id]);
                if (isNaN(n)) return dash;
                const cls = n >= 4 ? 'text-success' : (n === 3 ? 'text-warning' : 'text-danger');
                let html = '<span class="eero-bars ' + cls + '" title="' + n + '/5">';
                for (let i = 1; i <= 5; i++) {
                    html += '<i style="height: ' + (i * 20) + '%"' + (i > n ? ' class="off"' : '') + '></i>';
                }
                return html + '</span>';
            },
            uptime: function (column, row) {
                const s = parseInt(row.uptime);
                if (isNaN(s)) return dash;
                const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
                return d ? d + 'd ' + h + 'h' : (h ? h + 'h ' + m + 'm' : m + 'm');
            },
            signal: function (column, row) {
                const v = parseInt(row.signal);
                if (isNaN(v)) return dash;
                /* how well the eero hears the client: -70 or better is good for anything; to -85 is fine for
                   devices that send little (locks, shades, plugs: eero often gives those 4-5 bars at -80); below
                   -85 connections start to fail */
                const cls = v >= -70 ? 'text-success' : (v >= -85 ? 'text-warning' : 'text-danger');
                const tip = v >= -70 ? '{{ lang._('Good') }}' : (v >= -85 ? '{{ lang._('Fair: fine for devices that send little') }}' : '{{ lang._('Poor') }}');
                return '<span title="' + tip + '"><i class="fa fa-circle ' + cls + '"></i>&nbsp; ' + v + ' dBm</span>';
            },
            when: function (column, row) {
                return esc(when(row.ts));
            },
            move: function (column, row) {
                return row.event === 'band' ? esc(row.to_unit) : esc(row.from_unit) + ' → ' + esc(row.to_unit);
            },
            bands: function (column, row) {
                return row.band_from === row.band_to ? esc(ghz(row.band_to)) : esc(ghz(row.band_from)) + ' → ' + esc(ghz(row.band_to));
            },
            seen: function (column, row) {
                if (row.connected) return '{{ lang._('now') }}';
                const t = Date.parse(row.last_seen);
                return isNaN(t) ? dash : esc(new Date(t).toLocaleString());
            }
        };
        const grids = {};

        /* a clear (×) button at the end of each grid's search field (as in os-loupe): shown while there is
           text; the grid searches on keyup, so clearing is passed on as one */
        function clearable(id) {
            const $f = $('#' + id + '-search-field');
            if (!$f.length || $f.next('.eero-clear').length) return;
            const $x = $('<span class="input-group-btn eero-clear"><button class="btn btn-default" type="button" title="{{ lang._("Clear") }}"><i class="fa fa-times"></i></button></span>');
            $f.after($x);
            const sync = () => $x.toggle($f.val() !== '');
            $f.on('input keyup', sync);
            $x.find('button').on('click', function () {
                $f.val('').trigger('keyup').focus();
                sync();
            });
            sync();
        }

        function grid(id, endpoint, extra) {
            if (grids[id]) {
                $('#' + id).bootgrid('reload');
                return;
            }
            grids[id] = fitGrid(id, (fit) => $('#' + id).UIBootgrid({
                search: endpoint,
                options: {
                    selection: false,
                    multiSelect: false,
                    rowCount: [-1, 25, 50],
                    requestHandler: function (request) { return Object.assign(request, extra ? extra() : {}); },
                    formatters: formatters
                },
                tabulatorOptions: fit
            }));
            clearable(id);
        }
        /* ---- fitGrid: grid columns sized as a plain HTML table sizes them. The same in os-eero and os-loupe: keep
           the two copies identical. Core's grids give every column an equal share (Tabulator's fitColumns); here
           each column is as wide as its content (re-measured on every load, none wider than 300 px to start: longer
           text wraps or is cut off), the width left over is shared out in proportion to content, and when the
           content is wider than the grid, columns whose <th> has data-yield (less important ones) give way first,
           down to 100 px each, before it scrolls sideways.
           make(tabulatorOptions) builds the grid (UIBootgrid); options, as a tree grid's, merge over ours. ---- */
        function fitGrid(id, make, options) {
            const yields = $('#' + id + ' th[data-yield]').map((i, th) => $(th).attr('data-column-id')).get();
            const grid = make(Object.assign({layout: 'fitDataFill', layoutColumnsOnNewData: true,
                columnDefaults: {maxInitialWidth: 300}}, options || {}));
            const table = $('#' + id).data('UIBootgrid').getTable();
            /* again whenever the grid's own width changes: the window, a tab shown, or a vertical scrollbar coming
               or going (that happens after the render) */
            let watching = false;
            table.on('renderComplete', () => {
                fitSpread(table, yields);
                const holder = table.element.querySelector('.tabulator-tableholder');
                if (!watching && holder) {
                    new ResizeObserver(() => fitSpread(table, yields)).observe(holder);
                    watching = true;
                }
            });
            return grid;
        }
        function fitSpread(table, yields) {
            const holder = table.element.querySelector('.tabulator-tableholder');
            const cols = table.getColumns().filter(c => c.isVisible());
            if (!holder || !holder.clientWidth || !cols.length) return;                  /* hidden: done when shown */
            cols.forEach(c => { if (c.getWidth() !== c.fitSet) c.fitBase = c.getWidth(); });   /* laid out afresh */
            const base = cols.reduce((sum, c) => sum + c.fitBase, 0);
            if (base <= 0) return;
            /* the table comes out a little wider than its columns (1 px in Safari: a border or rounding); measured,
               so the columns leave that much room and nothing scrolls sideways */
            const tbl = holder.querySelector('.tabulator-table');
            const extra = tbl ? Math.max(0, tbl.offsetWidth - cols.reduce((sum, c) => sum + c.getWidth(), 0)) : 0;
            const spare = holder.clientWidth - extra - base;
            let wants;
            if (spare >= 0) {
                wants = cols.map(c => c.fitBase + Math.floor(spare * c.fitBase / base));
                wants[0] += base + spare - wants.reduce((sum, w) => sum + w, 0);   /* rounding leftovers: the first column */
            } else {
                const give = cols.map(c => yields.includes(c.getField()) ? Math.max(0, c.fitBase - 100) : 0);
                const giveAll = give.reduce((sum, g) => sum + g, 0);
                const take = Math.min(-spare, giveAll);
                wants = cols.map((c, i) => c.fitBase - (giveAll ? Math.ceil(take * give[i] / giveAll) : 0));
            }
            cols.forEach((c, i) => {
                if (Math.abs(wants[i] - c.getWidth()) > 1) c.setWidth(wants[i]);
                c.fitSet = c.getWidth();            /* what it is now, so a 1 px miss isn't taken for a fresh layout */
            });
        }
        /* ---- end fitGrid ---- */
        let clientsShow = '';
        let hours = 24;
        $('#clients_show button').on('click', function () {
            const show = $(this).data('show');
            if (show === 'moves') {
                window.location.hash = '#moves';
                return;
            }
            clientsShow = show;
            if (window.location.hash !== '#clients') {
                window.location.hash = '#clients';         /* the hashchange shows the list */
            } else {
                showClients();
            }
        });
        $('.eero-period button').on('click', function () {
            hours = parseInt($(this).data('hours'));
            load($('#maintabs li.active a').attr('href'));
        });

        function when(ts) {
            const d = new Date(ts * 1000);
            const today = new Date().toDateString() === d.toDateString();
            return today ? d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})
                : d.toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
        }
        function ghz(band) {
            return band ? plain(band) + ' GHz' : '';
        }
        function lastDays(days) {
            days = Math.round(days);
            return days === 1 ? '{{ lang._('last 24 hours') }}' : '{{ lang._('last') }} ' + days + ' {{ lang._('days') }}';
        }
        function duration(sec) {
            const h = Math.floor(sec / 3600), m = Math.round(sec % 3600 / 60);
            return h ? h + 'h ' + m + 'm' : m + 'm';
        }
        function views(view) {
            $('#clients_list').toggle(view === 'list');
            $('#clients_moves').toggle(view === 'moves');
            $('#client_detail').toggle(view === 'client');
            $('#clients_bar').toggle(view !== 'client');
            $('#clients_show button').removeClass('active');
            $('#clients_show button[data-show="' + (view === 'moves' ? 'moves' : clientsShow) + '"]').addClass('active');
            $('#clients_bar .eero-period').toggle(view !== 'list');
            $('.eero-period button').removeClass('active').filter('[data-hours="' + hours + '"]').addClass('active');
        }
        function showClients() {
            views('list');
            grid('grid_clients', '/api/eero/report/search_clients', () => ({show: clientsShow}));
        }
        function showMoves() {
            views('moves');
            grid('grid_moves', '/api/eero/report/search_moves', () => ({hours: hours}));
        }

        const MOVE = {
            roamed: e => esc(e.from_unit) + ' → <strong>' + esc(e.to_unit) + '</strong>',
            band: e => esc(e.to_unit) + ': ' + esc(ghz(e.band_from)) + ' → ' + esc(ghz(e.band_to)),
            connected: e => '{{ lang._('joined') }} <strong>' + esc(e.to_unit) + '</strong>',
            disconnected: e => '{{ lang._('left') }} ' + esc(e.from_unit)
        };
        function moveText(e) {
            const band = e.event === 'roamed' && e.band_from !== e.band_to ? ' <span class="text-muted">(' + esc(ghz(e.band_from)) + ' → ' + esc(ghz(e.band_to)) + ')</span>' : '';
            return (MOVE[e.event] ? MOVE[e.event](e) : esc(e.event)) + band;
        }
        const BAR = ['progress-bar-success', 'progress-bar-info', 'progress-bar-warning', 'progress-bar-danger', ''];
        function showClient(mac) {
            views('client');
            ajaxGet('/api/eero/report/client/' + encodeURIComponent(mac) + '/' + hours, {}, function (page) {
                const $d = $('#client_detail_body').empty();
                if (!page || page.error || !page.client) {
                    $d.text(page && page.error ? plain(page.error) : '{{ lang._('eero does not know this client.') }}');
                    return;
                }
                const c = page.client;
                const icon = /^[a-z0-9 -]+$/.test(c.icon || '') ? '<i class="' + c.icon + ' fa-fw text-muted"></i> ' : '';
                const now = c.connected
                    ? '{{ lang._('Now on') }} <strong>' + esc(c.unit) + '</strong>' + (c.band ? ' · ' + esc(c.band) : '')
                      + (c.signal !== null ? ' · ' + esc(c.signal) + ' dBm' : '') + (c.quality !== null ? ' · {{ lang._('quality') }} ' + esc(c.quality) + '/5' : '')
                    : '{{ lang._('Not connected') }}' + (c.last_seen ? ', {{ lang._('last seen') }} ' + esc(new Date(Date.parse(plain(c.last_seen))).toLocaleString()) : '');
                $d.append($('<h2 class="eero-detail-title"/>').html(icon + esc(c.name) + (c.guest ? guestLabel : '') + (c.paused ? pausedLabel : '')
                    + ' <small class="text-muted">' + esc([plain(c.type), plain(c.mac) + (c.private_mac ? ' {{ lang._('(private address)') }}' : '')].filter(Boolean).join(' · '))
                    + (c.ip ? ' · ' + formatters.address({id: 'ip'}, c) : '') + '</small>'),
                    $('<p/>').html(now));
                if (canPause) {
                    $d.append($('<p/>').append($('<button type="button" class="btn btn-default btn-xs eero-pause"/>')
                        .attr({'data-mac': plain(c.mac), 'data-name': plain(c.name), 'data-paused': c.paused ? '1' : '0'})
                        .html(c.paused ? '<i class="fa fa-play fa-fw"></i> {{ lang._('Resume internet') }}'
                                       : '<i class="fa fa-pause fa-fw"></i> {{ lang._('Pause internet') }}')));
                }

                if (!page.history_since) {
                    $d.append($('<p class="text-muted"/>').text('{{ lang._('No history yet: it starts a minute after the first update from eero.') }}'));
                    return;
                }
                const $bar = $('<div class="progress" style="margin-bottom: 6px"/>');
                const $legend = $('<p/>');
                const colours = {};
                page.time.forEach(function (t, i) {
                    const away = t.unit === null;
                    const cls = away ? '' : (colours[t.unit] = BAR[Object.keys(colours).length % BAR.length]);
                    const label = away ? '{{ lang._('Not connected') }}' : plain(t.unit);
                    $bar.append($('<div class="progress-bar ' + cls + '"/>').css({width: t.share + '%'})
                        .css(away ? {background: '#ddd'} : {}).attr('title', label + ': ' + duration(t.seconds)));
                    $legend.append(i ? ' · ' : '', $('<span/>').text(label + ' ' + Math.round(t.share) + '%'));
                });
                const since = page.since > Date.now() / 1000 - page.hours * 3600 + 120
                    ? ' ({{ lang._('history starts') }} ' + when(page.since) + ')' : '';
                $d.append($('<h4/>').text('{{ lang._('Time on each unit') }}, ' + lastDays(page.hours / 24) + since), $bar, $legend);

                const $t = $('<tbody/>');
                page.events.forEach(function (e) {
                    $t.append($('<tr/>').append($('<td style="width: 9em"/>').text(when(e.ts)), $('<td/>').html(moveText(e))));
                });
                $d.append($('<h4/>').text('{{ lang._('Moves') }}, ' + lastDays(page.hours / 24)), page.events.length
                    ? $('<table class="table table-condensed table-striped"/>').append($t)
                    : $('<p class="text-muted"/>').text('{{ lang._('No moves in this period.') }}'));
            });
        }
        function table(head, rows) {
            /* rows: arrays of HTML cells (already escaped) */
            const $t = $('<table class="table table-condensed table-striped" style="margin-bottom: 20px"/>');
            if (head) $t.append($('<thead/>').append($('<tr/>').append(head.map(h => $('<th/>').text(h)))));
            const $b = $('<tbody/>');
            rows.forEach(r => $b.append($('<tr/>').append(r.map(c => $('<td/>').html(c)))));
            return $t.append($b);
        }
        function showUnits() {
            $('#units_list').show();
            $('#unit_detail').hide();
            grid('grid_units', '/api/eero/report/search_units');
        }
        function showUnit(id) {
            $('#units_list').hide();
            $('#unit_detail').show();
            ajaxGet('/api/eero/report/unit/' + encodeURIComponent(id), {}, function (page) {
                const $d = $('#unit_detail_body').empty();
                if (!page || page.error || !page.unit) {
                    $d.text(page && page.error ? plain(page.error) : '{{ lang._('eero does not know this unit.') }}');
                    return;
                }
                const u = page.unit;
                $d.append($('<h2 id="unit_title" class="eero-detail-title"/>').html(unitLabel(u, esc(u.name)) + renameButton(u)
                    + ' <small class="text-muted">' + esc([plain(u.model), plain(u.ip)].filter(Boolean).join(' · ')) + '</small>'));
                if (canReboot) {
                    /* an offline unit can't be told to reboot (eero answers error.eero.offline) */
                    /* the hint sits on a wrapper: a disabled button shows no tooltip */
                    $d.append($('<p/>').append($('<span style="display: inline-block"/>')
                        .attr('title', u.online ? '' : '{{ lang._('Offline: eero cannot reach it to reboot it') }}')
                        .append($('<button type="button" class="btn btn-default btn-xs eero-reboot"/>')
                            .attr({'data-id': plain(u.id), 'data-name': plain(u.name)}).prop('disabled', !u.online)
                            .html('<i class="fa fa-power-off"></i> {{ lang._('Reboot this unit') }}'))));
                }

                const reboot = Date.parse(plain(u.last_reboot));
                $d.append(table(null, [
                    ['{{ lang._('Backhaul') }}', esc(u.backhaul) + (u.mesh !== null ? ' &nbsp;' + formatters.bars({id: 'mesh'}, u) : '')],
                    ['{{ lang._('Up for') }}', formatters.uptime(null, u) + (isNaN(reboot) ? '' : ' <span class="text-muted">({{ lang._('since') }} ' + esc(new Date(reboot).toLocaleString()) + ')</span>')],
                    ['{{ lang._('Firmware') }}', esc(u.firmware) || dash],
                    ['{{ lang._('Power') }}', esc(u.power) || dash],
                    ['{{ lang._('Serial number') }}', esc(u.serial) || dash],
                    ['{{ lang._('MAC address') }}', esc(u.mac) || dash]
                ]).find('td:first-child').css('width', '30%').end());

                $d.append($('<h4/>').text('{{ lang._('Clients on this unit now') }} (' + page.clients.length + ')'));
                $d.append(page.clients.length
                    ? table(['{{ lang._('Name') }}', '{{ lang._('Band') }}', '{{ lang._('Signal') }}', '{{ lang._('Quality') }}', '{{ lang._('Type') }}'],
                        page.clients.map(c => [formatters.client(null, c), formatters.text({id: 'band'}, c), formatters.signal(null, c),
                            formatters.bars({id: 'quality'}, c), formatters.text({id: 'type'}, c)]))
                    : $('<p class="text-muted"/>').text('{{ lang._('No Wi-Fi clients.') }}'));

                if (page.radios.length) {
                    $d.append($('<h4/>').text('{{ lang._('Radios') }}'),
                        table(['{{ lang._('Band') }}', '{{ lang._('Channel') }}', '{{ lang._('Width') }}', '{{ lang._('Clients') }}', '{{ lang._('Transmit power') }}'],
                            page.radios.map(r => [esc(r.band), r.channel != null ? esc(r.channel) : dash, r.width ? esc(r.width) + ' MHz' : dash,
                                r.clients != null ? esc(r.clients) : dash,
                                r.tx_power ? esc(r.tx_power) + ' dBm' : dash])));
                }
                if (page.ports.length) {
                    $d.append($('<h4/>').text('{{ lang._('Ports') }}'),
                        $('<p class="text-muted"/>').text('{{ lang._('Seen on the port: devices that announce themselves (LLDP) on the network behind it.') }}'),
                        table(['{{ lang._('Port') }}', '{{ lang._('Link') }}', '{{ lang._('Role') }}', '{{ lang._('Seen on the port') }}'],
                            page.ports.map(p => [esc(p.port),
                                p.link ? '<i class="fa fa-circle text-success"></i>&nbsp; ' + (esc(p.speed) || '{{ lang._('up') }}') : '<span class="text-muted">{{ lang._('no link') }}</span>',
                                p.uplink ? '{{ lang._('Uplink') }}' : dash,
                                p.neighbours.length ? p.neighbours.map(esc).join(', ') : dash])));
                }

                if (!page.history_since) {
                    $d.append($('<p class="text-muted"/>').text('{{ lang._('No history yet: it starts a minute after the first update from eero.') }}'));
                    return;
                }
                const STATE = {
                    offline: '<span class="label label-danger">{{ lang._('Went offline') }}</span>',
                    online: '<span class="label label-success">{{ lang._('Back online') }}</span>',
                    rebooted: '<span class="label label-warning">{{ lang._('Rebooted') }}</span>',
                    primary: '<span class="label label-info">{{ lang._('Became primary') }}</span>'
                };
                /* why it went offline, as eero said: its state (rebooting, ...) or a lost contact */
                const detail = e => e.detail ? ' <span class="text-muted">(' + esc(e.detail) + ')</span>' : '';
                $d.append($('<h4/>').text('{{ lang._('Status changes') }}, ' + lastDays(page.days)), page.events.length
                    ? table(null, page.events.map(e => [esc(when(e.ts)), (STATE[e.event] || esc(e.event)) + detail(e)]))
                        .find('td:first-child').css('width', '9em').end()
                    : $('<p class="text-muted"/>').text('{{ lang._('None.') }}'));
                $d.append($('<h4/>').text('{{ lang._('Client moves on and off this unit, last 24 hours') }}'), page.moves.length
                    ? table(null, page.moves.map(e => [esc(when(e.ts)), formatters.client(null, e), moveText(e)]))
                        .find('td:first-child').css('width', '9em').end()
                    : $('<p class="text-muted"/>').text('{{ lang._('No moves in the last 24 hours.') }}'));
            });
        }
        function showNetwork() {
            ajaxGet('/api/eero/report/network', {}, function (groups) {
                if (!Array.isArray(groups) || !groups.length) {
                    $('#network_body').text('{{ lang._('Nothing from eero yet. Sign in on the Settings tab; the first update takes a few seconds.') }}');
                    return;
                }
                const box = $('<div/>');
                groups.forEach(function (g) {
                    const tbody = $('<tbody/>');
                    g.rows.forEach(function (r, i) {
                        const value = $('<td/>').text(plain(r[1]));
                        if (g.update && g.update.row === i) {   /* the waiting version: opens its release notes */
                            value.empty().append($('<a href="#" class="eero-notes"/>').text(plain(r[1])).data('update', g.update));
                        }
                        tbody.append($('<tr/>').append($('<td style="width: 30%"/>').text(plain(r[0])), value));
                    });
                    box.append($('<h4/>').text(plain(g.title)));
                    box.append($('<table class="table table-striped table-condensed" style="margin-bottom: 20px"/>').append(tbody));
                    if (g.guest) {
                        box.children('table').last().css('margin-bottom', '10px');
                        box.append(guestExtras(g.guest));
                    }
                });
                if (canReboot) {
                    box.prepend($('<p/>').append($('<button type="button" class="btn btn-default btn-xs eero-reboot" data-id="all"/>')
                        .html('<i class="fa fa-power-off"></i> {{ lang._('Reboot all units') }}')));
                }
                $('#network_body').empty().append(box);
            });
        }
        /* --- the guest network: who is on it (Overview); on/off, name, password, and its password with a QR code to
           join and a card to print (Settings) */
        function guestExtras(gn) {
            const out = $('<div style="margin-bottom: 20px"/>');
            if (gn.guests.length) {
                out.append(table(['{{ lang._('Guest') }}', '{{ lang._('Unit') }}', '{{ lang._('Band') }}', '{{ lang._('Signal') }}', '{{ lang._('Quality') }}'],
                    gn.guests.map(c => [formatters.client(null, Object.assign({}, c, {guest: false})), formatters.text({id: 'unit'}, c),
                        formatters.text({id: 'band'}, c), formatters.signal(null, c), formatters.bars({id: 'quality'}, c)])));
            }
            return out;
        }
        let guestNow = null;                    /* the guest network as last read: {enabled, name, guests} */
        function loadGuest() {
            ajaxGet('/api/eero/report/network', {}, function (groups) {
                const g = (Array.isArray(groups) ? groups : []).find(x => x.guest);
                guestNow = g ? g.guest : null;
                $('#guest_form').toggle(!!guestNow);
                $('#guest_none').toggle(!guestNow);
                if (!guestNow) return;
                $('#guest_on').prop('checked', guestNow.enabled);
                $('#guest_name').val(plain(guestNow.name));
                $('#guest_password').val('');
                $('#guest_error').text('');
                guestWarning();
            });
        }
        function guestWarning() {
            const n = guestNow ? guestNow.guests.length : 0;
            const off = guestNow && guestNow.enabled && !$('#guest_on').prop('checked');
            const text = !n ? '' : off ? n + ' {{ lang._('connected guest(s) will be disconnected.') }}'
                : $('#guest_password').val() ? n + ' {{ lang._('connected guest(s) will be disconnected until they enter the new password.') }}' : '';
            $('#guest_warning').text(text).toggle(!!text);
        }
        $('#guest_on, #guest_password').on('change input', guestWarning);
        $('#guest_save').on('click', function () {
            const btn = $(this).prop('disabled', true);
            const spin = $('#guest_save_progress').addClass('fa fa-spinner fa-pulse');
            $('#guest_error').text('');
            post('/api/eero/guest/set', {enabled: $('#guest_on').prop('checked') ? '1' : '0', name: $('#guest_name').val(),
                password: $('#guest_password').val()}, function (message) {
                btn.prop('disabled', false); spin.removeClass('fa fa-spinner fa-pulse');
                if (message) {
                    loadGuest();                        /* a partial change shows at once */
                    setTimeout(() => $('#guest_error').text(plain(message)), 300);
                } else {
                    loadGuest();
                    $('#guest_saved').stop(true).show().delay(2500).fadeOut();
                }
            });
        });
        $('#guest_show').on('click', () => guestShow(guestNow || {enabled: true}));
        /* the Wi-Fi QR code phones read with the camera (WIFI:T:WPA;S:<name>;P:<password>;;), special characters escaped */
        function wifiQR(name, password) {
            const q = s => s.replace(/([\\;,:"])/g, '\\$1');
            return 'WIFI:T:WPA;S:' + q(name) + ';P:' + q(password) + ';;';
        }
        function guestShow(gn) {
            ajaxCall('/api/eero/guest/password', {}, function (r) {
                if (!r || r.result !== 'ok') {
                    BootstrapDialog.show({
                        type: BootstrapDialog.TYPE_DANGER,
                        title: '{{ lang._('Guest network') }}',
                        message: $('<div/>').text(plain((r && r.message) || '{{ lang._('Something went wrong. Try again.') }}')),
                        buttons: [{label: '{{ lang._('Close') }}', action: dlg => dlg.close()}]
                    });
                    return;
                }
                const name = plain(r.name), password = plain(r.password);
                const qr = $('<div class="eero-qr"/>').qrcode({data: wifiQR(name, password), cellSize: 6, margin: 4});
                const body = $('<div class="eero-guest-card"/>').append(
                    gn.enabled ? '' : $('<p class="text-warning"/>').text('{{ lang._('The guest network is off. Turn it on with Edit for guests to join.') }}'),
                    $('<div class="eero-guest-label"/>').text('{{ lang._('Wi-Fi name') }}'),
                    $('<div class="eero-guest-value"/>').text(name),
                    $('<div class="eero-guest-label"/>').text('{{ lang._('Password') }}'),
                    $('<div class="eero-guest-value eero-guest-pw"/>').text(password || '{{ lang._('(none: the network is open)') }}'),
                    qr,
                    $('<p class="text-muted"/>').text('{{ lang._('Point a phone camera at the code to join.') }}'));
                BootstrapDialog.show({
                    title: '{{ lang._('Guest network') }}',
                    message: body,
                    type: BootstrapDialog.TYPE_DEFAULT,
                    buttons: [{
                        label: '{{ lang._('Copy password') }}',
                        icon: 'fa fa-clipboard',
                        action: function () {
                            const btn = this;           /* BootstrapDialog passes the button as this */
                            navigator.clipboard.writeText(password).then(() => btn.html('<i class="fa fa-check"></i> {{ lang._('Copied') }}'));
                        }
                    }, {
                        label: '{{ lang._('Print') }}',
                        icon: 'fa fa-print',
                        action: () => printGuestCard(name, password, qr.find('img').attr('src'))
                    }, {label: '{{ lang._('Close') }}', cssClass: 'btn-primary', action: dlg => dlg.close()}]
                });
            });
        }
        /* a card for the guest room: the name, the password and the code, nothing else */
        function printGuestCard(name, password, img) {
            const w = window.open('', '_blank', 'width=480,height=640');
            if (!w) return;
            const d = w.document;
            d.title = name;
            const style = d.createElement('style');
            style.textContent = 'body{font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;text-align:center;margin:48px 24px;color:#111}'
                + 'h1{font-size:28px;font-weight:500;margin:0 0 28px}.l{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:#666;margin-top:18px}'
                + '.v{font-size:26px;margin-top:4px}.pw{font-family:Menlo,monospace;letter-spacing:.05em}img{width:240px;height:240px;margin-top:28px;image-rendering:pixelated}'
                + 'p{color:#666;font-size:14px;margin-top:12px}';
            d.head.appendChild(style);
            const add = (tag, cls, text) => { const e = d.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; d.body.appendChild(e); return e; };
            add('h1', '', '{{ lang._('Wi-Fi for guests') }}');
            add('div', 'l', '{{ lang._('Network') }}'); add('div', 'v', name);
            add('div', 'l', '{{ lang._('Password') }}'); add('div', 'v pw', password);
            if (img) { add('img').src = img; }
            add('p', '', '{{ lang._('Point your phone camera at the code to join.') }}');
            w.focus();
            setTimeout(() => w.print(), 250);
        }
        function load(tab) {
            if (tab === '#units') unitView ? showUnit(unitView) : showUnits();
            else if (tab === '#clients') ({list: showClients, moves: showMoves, client: () => showClient(clientView.mac)})[clientView.view]();
            else if (tab === '#overview') showNetwork();
            else if (tab === '#settings' && canGuest) loadGuest();
        }
        $('#maintabs a[data-toggle="tab"]').on('shown.bs.tab', function (e) { load(e.target.hash); });
        show(window.location.hash);
        setInterval(function () {
            const tab = $('#maintabs li.active a').attr('href');
            if (tab !== '#settings') load(tab);     /* Settings: never overwrite what is being typed */
        }, 60000);

        /* --- status line and the eero account (all from eerod's cache: the page never calls eero) */

        /* API answers reach the browser HTML-escaped by core (htmlspecialchars, ENT_NOQUOTES: & < > only;
           API-key clients get raw JSON). plain() undoes that once; esc() then escapes for HTML, quotes included. */
        function plain(s) {
            s = String(s ?? '');
            return s.includes('&') ? htmlDecode(s) : s;          /* core's helper (opnsense.js), as os-loupe does */
        }
        function esc(s) {
            return plain(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
        }
        function clock(ts) {
            return new Date(ts * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
        }
        function ago(ts) {
            const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
            return s < 90 ? s + ' s' : Math.round(s / 60) + ' min';
        }

        /* only users who may sign in get the link */
        const SIGNIN = canSettings ? '<a href="#" class="eero-signin">{{ lang._('Sign in') }}</a>' : '';
        function statusLine(st) {
            const net = st.network ? ' <strong>' + esc(st.network) + '</strong>' : '';
            if (!st.running) {
                return ['text-muted', '{{ lang._('Service stopped. Enable it on the Settings tab.') }}'];
            }
            switch (st.status) {
                case 'ok':
                    return ['text-success', '{{ lang._('Connected to') }}' + net + ' · {{ lang._('updated') }} ' + ago(st.last_ok) + ' {{ lang._('ago') }}'];
                case 'starting':
                    return ['text-info', '{{ lang._('Signed in, fetching from eero…') }}'];
                case 'needs_login':
                    return ['text-warning', esc(st.message || '{{ lang._('Not signed in to eero') }}') + '. ' + SIGNIN];
                case 'rate_limited':
                    return ['text-warning', '{{ lang._('eero is limiting requests; trying again at') }} ' + clock(st.next_try)];
                default:
                    return ['text-danger', esc(st.message || '{{ lang._('Cannot reach eero') }}') +
                        (st.next_try ? '; {{ lang._('trying again at') }} ' + clock(st.next_try) : '')];
            }
        }
        function refreshStatus() {
            ajaxGet('/api/eero/account/status', {}, function (st) {
                if (!st || st.status === undefined) {
                    return;
                }
                const [cls, html] = statusLine(st);
                $('#eero_status_dot').removeClass('text-success text-info text-warning text-danger text-muted').addClass(cls);
                $('#eero_status_text').html(html);
                const s = st.session || {};
                $('#eero_account_text').html(s.signed_in
                    ? '{{ lang._('Signed in') }}' + (st.network ? ' {{ lang._('to') }} <strong>' + esc(st.network) + '</strong>' : '') +
                      (s.since ? ' {{ lang._('since') }} ' + esc(new Date(s.since * 1000).toLocaleString()) : '') + '.'
                    : '{{ lang._('Not signed in.') }}');
                $('#eero_signin').text(s.signed_in ? '{{ lang._('Sign in again') }}' : '{{ lang._('Sign in') }}');
                $('#eero_signout').toggle(!!s.signed_in);
            });
        }
        refreshStatus();
        setInterval(refreshStatus, 15000);

        /* --- sign in: 1) email or phone, eero sends a code; 2) the code */

        function askDialog(title, label, help, button, inputType, send, value) {
            const input = $('<input class="form-control"/>').attr('type', inputType).val(value || '');
            const error = $('<div class="text-danger" style="margin-top: 8px"/>');
            const body = $('<div/>').append($('<label/>').text(label), input,
                $('<p class="help-block"/>').text(help), error);
            BootstrapDialog.show({
                title: title,
                message: body,
                type: BootstrapDialog.TYPE_DEFAULT,
                onshown: function () { input.focus(); },
                buttons: [{
                    label: '{{ lang._('Cancel') }}',
                    action: function (dlg) { dlg.close(); }
                }, {
                    id: 'eero_dialog_go',
                    label: button,
                    cssClass: 'btn-primary',
                    hotkey: 13,
                    action: function (dlg) {
                        const btn = dlg.getButton('eero_dialog_go');
                        btn.disable(); btn.spin(); error.text('');
                        send(input.val(), function (message) {          // message: null on success
                            btn.enable(); btn.stopSpin();
                            if (message) {
                                error.text(plain(message));
                            } else {
                                dlg.close();
                            }
                        });
                    }
                }]
            });
        }
        function post(url, data, done) {
            ajaxCall(url, data, function (r) {
                done(r && r.result === 'ok' ? null : ((r && r.message) || '{{ lang._('Something went wrong. Try again.') }}'));
            });
        }
        function signIn() {
            askDialog('{{ lang._('Sign in to eero') }}', '{{ lang._('Email address or phone number') }}',
                '{{ lang._('The one your eero account uses. eero will email or text you a code. It is not stored.') }}',
                '{{ lang._('Send code') }}', 'text',
                function (who, done) {
                    post('/api/eero/account/signin', {identifier: who}, function (message) {
                        done(message);
                        if (!message) {
                            askDialog('{{ lang._('Sign in to eero') }}', '{{ lang._('Code') }}',
                                '{{ lang._('The code eero just sent you. It works for 15 minutes.') }}',
                                '{{ lang._('Sign in') }}', 'text',
                                function (code, done2) {
                                    post('/api/eero/account/verify', {code: code}, function (message2) {
                                        done2(message2);
                                        if (!message2) {
                                            refreshStatus();
                                        }
                                    });
                                });
                        }
                    });
                });
        }
        $(document).on('click', '#eero_signin, .eero-signin', function (e) {
            e.preventDefault();
            signIn();
        });
        /* rename a unit: the one change the plugin makes to eero */
        $(document).on('click', '.eero-edit', function (e) {
            e.preventDefault();
            e.stopPropagation();
            const id = String($(this).attr('data-id')), name = plain($(this).attr('data-name'));
            askDialog('{{ lang._('Rename unit') }}', '{{ lang._('Name') }}',
                '{{ lang._('The name eero shows for this unit, in the eero app too.') }}', '{{ lang._('Rename') }}', 'text',
                function (newName, done) {
                    post('/api/eero/units/rename', {id: id, name: newName}, function (message) {
                        done(message);
                        if (!message) load($('#maintabs li.active a').attr('href'));
                    });
                }, name);
        });
        /* reboot one unit or all of them: say what it does, then ask */
        $(document).on('click', '.eero-reboot', function () {
            const id = String($(this).attr('data-id'));
            const all = id === 'all';
            const message = all
                ? '{{ lang._('Every eero unit restarts. Wi-Fi is down everywhere, and anything plugged into an eero loses its connection, for about 3 minutes.') }}'
                : $('<div/>').text($(this).attr('data-name')).html() + ' {{ lang._('restarts and is gone for a few minutes. Its Wi-Fi clients move to another unit if they can reach one; the rest, and anything plugged into it, lose their connection until it is back.') }}';
            BootstrapDialog.confirm({
                title: all ? '{{ lang._('Reboot all units') }}' : '{{ lang._('Reboot this unit') }}',
                message: message,
                type: BootstrapDialog.TYPE_DANGER,
                btnOKLabel: '{{ lang._('Reboot') }}',
                btnOKClass: 'btn-danger',
                callback: function (yes) {
                    if (!yes) return;
                    post('/api/eero/units/reboot', {id: id}, function (failure) {
                        BootstrapDialog.show({
                            type: failure ? BootstrapDialog.TYPE_DANGER : BootstrapDialog.TYPE_INFO,
                            title: failure ? '{{ lang._('Not rebooted') }}' : '{{ lang._('Rebooting') }}',
                            message: failure ? $('<div/>').text(plain(failure)) : '{{ lang._('eero is restarting it now. Units show as offline here once eero reports it, which can take a minute or two.') }}',
                            buttons: [{label: '{{ lang._('Close') }}', action: dlg => dlg.close()}]
                        });
                    });
                }
            });
        });
        /* pause a client's internet (ask first: it cuts the device off), or resume it */
        $(document).on('click', '.eero-pause', function () {
            const mac = String($(this).attr('data-mac'));
            const resume = $(this).attr('data-paused') === '1';
            const name = $('<div/>').text($(this).attr('data-name')).html();     /* set with .attr(plain()): decoded already */
            function send() {
                post('/api/eero/clients/pause', {mac: mac, paused: resume ? '0' : '1'}, function (failure) {
                    if (failure) {
                        BootstrapDialog.show({
                            type: BootstrapDialog.TYPE_DANGER,
                            title: resume ? '{{ lang._('Not resumed') }}' : '{{ lang._('Not paused') }}',
                            message: $('<div/>').text(plain(failure)),
                            buttons: [{label: '{{ lang._('Close') }}', action: dlg => dlg.close()}]
                        });
                    } else {
                        load($('#maintabs li.active a').attr('href'));
                    }
                });
            }
            if (resume) {
                send();
                return;
            }
            BootstrapDialog.confirm({
                title: '{{ lang._('Pause internet') }}',
                message: name + ' {{ lang._('stays on the Wi-Fi but reaches nothing outside the network until it is resumed, here or in the eero app.') }}',
                type: BootstrapDialog.TYPE_WARNING,
                btnOKLabel: '{{ lang._('Pause') }}',
                btnOKClass: 'btn-warning',
                callback: function (yes) { if (yes) send(); }
            });
        });
        /* the waiting firmware update: its release notes (like core's changelog dialog), then Update now. Installing
           is like rebooting every unit, so the same warning */
        function installUpdate() {
            post('/api/eero/units/update', {}, function (failure) {
                BootstrapDialog.show({
                    type: failure ? BootstrapDialog.TYPE_DANGER : BootstrapDialog.TYPE_INFO,
                    title: failure ? '{{ lang._('Not installed') }}' : '{{ lang._('Installing') }}',
                    message: failure ? $('<div/>').text(plain(failure)) : '{{ lang._('eero is installing the update now. Units show as offline here while they restart, and the new firmware once eero reports it.') }}',
                    buttons: [{label: '{{ lang._('Close') }}', action: dlg => dlg.close()}]
                });
                if (!failure) showNetwork();
            });
        }
        $(document).on('click', '.eero-notes', function (e) {
            e.preventDefault();
            const update = $(this).data('update') || {}, notes = update.notes || [];
            const heading = n => plain(n.title) + (n.date ? ' (' + plain(n.date) + ')' : '');
            const body = $('<div/>');
            notes.forEach(function (n) {
                if (notes.length > 1) body.append($('<h4/>').text(heading(n)));
                const list = $('<ul/>');
                n.features.forEach(f => list.append($('<li/>').text(plain(f))));
                body.append(n.features.length ? list : $('<p class="text-muted"/>').text('{{ lang._('No notes for this release.') }}'));
            });
            if (!notes.length) {
                body.append($('<p class="text-muted"/>').text('{{ lang._('eero has not published release notes for this update, or the router has not fetched them yet.') }}'));
            }
            const install = update.install && canReboot;
            body.append($('<hr/>'), $('<p/>').text(install
                ? '{{ lang._('eero installs the update on every unit, and each one restarts. Wi-Fi goes down everywhere, and anything plugged into an eero loses its connection, for several minutes.') }}'
                : (canReboot ? '{{ lang._('eero cannot install this update right now: it may be installing it already, or was asked to in the last half hour.') }}'
                             : '{{ lang._('Installing updates needs the privilege to reboot eero units.') }}')));
            BootstrapDialog.show({
                type: BootstrapDialog.TYPE_PRIMARY,
                title: notes.length === 1 ? heading(notes[0]) : '{{ lang._('eero firmware update') }} ' + $(this).text(),
                message: body,
                buttons: install ? [{
                    label: '{{ lang._('Update now') }}',
                    cssClass: 'btn-primary',
                    action: function (dlg) { dlg.close(); installUpdate(); }
                }, {
                    label: '{{ lang._('Cancel') }}',
                    action: dlg => dlg.close()
                }] : [{label: '{{ lang._('Close') }}', action: dlg => dlg.close()}]
            });
        });
        $('#eero_signout').on('click', function () {
            BootstrapDialog.confirm({
                title: '{{ lang._('Sign out of eero') }}',
                message: '{{ lang._('The router stops reading your eero network until you sign in again. History is kept.') }}',
                type: BootstrapDialog.TYPE_WARNING,
                btnOKLabel: '{{ lang._('Sign out') }}',
                callback: function (yes) {
                    if (yes) {
                        post('/api/eero/account/signout', {}, function () { refreshStatus(); });
                    }
                }
            });
        });
    });
</script>

<p id="eero_status" style="margin: 0 0 10px 2px">
    <i id="eero_status_dot" class="fa fa-circle text-muted"></i>&nbsp; <span id="eero_status_text">{{ lang._('Checking…') }}</span>
</p>

<ul class="nav nav-tabs" data-tabs="tabs" id="maintabs">
    <li><a data-toggle="tab" href="#units">{{ lang._('Units') }}</a></li>
    <li><a data-toggle="tab" href="#clients">{{ lang._('Clients') }}</a></li>
    <li><a data-toggle="tab" href="#overview">{{ lang._('Overview') }}</a></li>
{% if canSettings or canGuest %}
    <li><a data-toggle="tab" href="#settings">{{ lang._('Settings') }}</a></li>
{% endif %}
</ul>
<div class="tab-content content-box">
    <div id="units" class="tab-pane fade in">
        <div id="unit_detail" style="display: none; padding: 10px">
            <p><a href="#units">← {{ lang._('All units') }}</a></p>
            <div id="unit_detail_body">{{ lang._('Loading…') }}</div>
        </div>
        <div id="units_list">
        <table id="grid_units" class="table table-condensed table-hover table-striped table-responsive">
            <thead><tr>
                <th data-column-id="id" data-identifier="true" data-visible="false">ID</th>
                <th data-column-id="name" data-formatter="unit">{{ lang._('Name') }}</th>
                <th data-column-id="model" data-formatter="text">{{ lang._('Model') }}</th>
                <th data-column-id="ip" data-formatter="text">{{ lang._('Address') }}</th>
                <th data-column-id="backhaul" data-formatter="text">{{ lang._('Backhaul') }}</th>
                <th data-column-id="mesh" data-formatter="bars">{{ lang._('Mesh') }}</th>
                <th data-column-id="clients" data-type="numeric">{{ lang._('Clients') }}</th>
                <th data-column-id="uptime" data-formatter="uptime">{{ lang._('Up for') }}</th>
                <th data-column-id="firmware" data-formatter="text" data-visible="false">{{ lang._('Firmware') }}</th>
            </tr></thead>
            <tbody></tbody>
        </table>
        </div>
    </div>
    <div id="clients" class="tab-pane fade in">
        <div style="padding: 10px 10px 0" id="clients_bar">
            <div class="btn-group" id="clients_show">
                <button type="button" class="btn btn-default active" data-show="">{{ lang._('Connected now') }}</button>
                <button type="button" class="btn btn-default" data-show="all">{{ lang._('All known') }}</button>
                <button type="button" class="btn btn-default" data-show="moves">{{ lang._('Recent moves') }}</button>
            </div>
            <div class="btn-group eero-period" style="margin-left: 10px; display: none">
{% for d in periods %}
                <button type="button" class="btn btn-default" data-hours="{{ d * 24 }}">{{ d == 1 ? lang._('1 day') : d ~ ' ' ~ lang._('days') }}</button>
{% endfor %}
            </div>
        </div>
        <div id="clients_list">
        <table id="grid_clients" class="table table-condensed table-hover table-striped table-responsive">
            <thead><tr>
                <th data-column-id="mac" data-identifier="true" data-visible="false" data-formatter="text">{{ lang._('MAC address') }}</th>
                <th data-column-id="name" data-formatter="client">{{ lang._('Name') }}</th>
                <th data-column-id="unit" data-formatter="text">{{ lang._('Unit') }}</th>
                <th data-column-id="band" data-formatter="text">{{ lang._('Band') }}</th>
                <th data-column-id="signal" data-formatter="signal">{{ lang._('Signal') }}</th>
                <th data-column-id="quality" data-formatter="bars">{{ lang._('Quality') }}</th>
                <th data-column-id="ip" data-formatter="address">{{ lang._('Address') }}</th>
                <th data-column-id="type" data-formatter="text">{{ lang._('Type') }}</th>
                <th data-column-id="maker" data-formatter="text" data-visible="false">{{ lang._('Maker') }}</th>
                <th data-column-id="last_seen" data-formatter="seen">{{ lang._('Last seen') }}</th>
            </tr></thead>
            <tbody></tbody>
        </table>
        </div>
        <div id="clients_moves" style="display: none">
            <table id="grid_moves" class="table table-condensed table-hover table-striped table-responsive">
                <thead><tr>
                    <th data-column-id="id" data-identifier="true" data-visible="false">ID</th>
                    <th data-column-id="ts" data-formatter="when">{{ lang._('When') }}</th>
                    <th data-column-id="name" data-formatter="client">{{ lang._('Client') }}</th>
                    <th data-column-id="to_unit" data-formatter="move" data-sortable="false">{{ lang._('Moved') }}</th>
                    <th data-column-id="band_to" data-formatter="bands" data-sortable="false">{{ lang._('Band') }}</th>
                    <th data-column-id="type" data-formatter="text" data-visible="false">{{ lang._('Type') }}</th>
                </tr></thead>
                <tbody></tbody>
            </table>
        </div>
        <div id="client_detail" style="display: none; padding: 10px">
            <p><a href="#clients">← {{ lang._('All clients') }}</a></p>
            <div class="btn-group eero-period" style="margin-bottom: 15px">
{% for d in periods %}
                <button type="button" class="btn btn-default" data-hours="{{ d * 24 }}">{{ d == 1 ? lang._('1 day') : d ~ ' ' ~ lang._('days') }}</button>
{% endfor %}
            </div>
            <div id="client_detail_body">{{ lang._('Loading…') }}</div>
        </div>
    </div>
    <div id="overview" class="tab-pane fade in">
        <div id="network_body" style="padding: 10px">{{ lang._('Loading…') }}</div>
    </div>
{% if canSettings or canGuest %}
    <div id="settings" class="tab-pane fade in">
{% if canSettings %}
        {{ partial('layout_partials/base_form', ['fields': formSettings, 'id': 'frm_settings']) }}
        <div class="table-responsive">
            <table class="table table-striped table-condensed">
                <colgroup><col class="col-md-3"/><col class="col-md-9"/></colgroup>
                <tbody>
                    <tr>
                        <td><div class="control-label"><b>{{ lang._('eero account') }}</b></div></td>
                        <td>
                            <span id="eero_account_text">{{ lang._('Checking…') }}</span>
                            <div style="margin-top: 6px">
                                <button type="button" class="btn btn-default btn-xs" id="eero_signin">{{ lang._('Sign in') }}</button>
                                <button type="button" class="btn btn-default btn-xs" id="eero_signout" style="display: none">{{ lang._('Sign out') }}</button>
                            </div>
                            <div class="help-block">{{ lang._('Signing in or out takes effect right away; no need to Apply. The router signs in to eero like the app does. The session is kept on the router, readable only by the eero user the plugin runs as, and not in the configuration or its backups.') }}</div>
                        </td>
                    </tr>
                </tbody>
            </table>
        </div>
{% endif %}
{% if canGuest %}
        <div class="table-responsive">
            <table class="table table-striped table-condensed">
                <colgroup><col class="col-md-3"/><col class="col-md-9"/></colgroup>
                <thead><tr><th colspan="2"><div style="padding: 5px 0; font-size: 16px"><b>{{ lang._('Guest network') }}</b></div></th></tr></thead>
                <tbody id="guest_none" style="display: none">
                    <tr><td colspan="2" class="text-muted">{{ lang._('Nothing from eero yet: sign in to eero first.') }}</td></tr>
                </tbody>
                <tbody id="guest_form" style="display: none">
                    <tr>
                        <td><div class="control-label"><b>{{ lang._('Guest network') }}</b></div></td>
                        <td>
                            <label style="font-weight: normal"><input type="checkbox" id="guest_on"/> {{ lang._('On') }}</label>
                            <div class="help-block">{{ lang._('A separate Wi-Fi network for visitors: internet only, kept off the rest of the network by eero.') }}</div>
                        </td>
                    </tr>
                    <tr>
                        <td><div class="control-label"><b>{{ lang._('Wi-Fi name') }}</b></div></td>
                        <td>
                            <input type="text" class="form-control" id="guest_name" maxlength="32"/>
                            <div class="help-block">{{ lang._('What guests see in their Wi-Fi list. Up to 32 characters.') }}</div>
                        </td>
                    </tr>
                    <tr>
                        <td><div class="control-label"><b>{{ lang._('New password') }}</b></div></td>
                        <td>
                            <input type="text" class="form-control" id="guest_password" maxlength="63" autocomplete="off" spellcheck="false" placeholder="{{ lang._('Leave empty to keep the current password') }}"/>
                            <div class="help-block">{{ lang._('8 to 63 characters.') }}</div>
                        </td>
                    </tr>
                    <tr>
                        <td></td>
                        <td>
                            <p class="text-warning" id="guest_warning" style="display: none"></p>
                            <button type="button" class="btn btn-primary" id="guest_save">{{ lang._('Save') }} <i id="guest_save_progress"></i></button>
                            <button type="button" class="btn btn-default" id="guest_show"><i class="fa fa-qrcode"></i> {{ lang._('Show password and QR code') }}</button>
                            <span id="guest_saved" class="text-muted" style="display: none; margin-left: 8px"><i class="fa fa-check"></i> {{ lang._('Saved') }}</span>
                            <div class="text-danger" id="guest_error" style="margin-top: 8px"></div>
                            <div class="help-block">{{ lang._('Saved to eero right away; no need to Apply. Every change, and every look at the password, is logged with your user name; the password itself is not.') }}</div>
                        </td>
                    </tr>
                </tbody>
            </table>
        </div>
{% endif %}
    </div>
{% endif %}
</div>

{% if canSettings %}
<div class="eero-apply" style="display: none">
    {{ partial('layout_partials/base_apply_button', {'data_endpoint': '/api/eero/service/reconfigure', 'data_service_widget': 'eero', 'data_error_title': 'Error applying eero settings'}) }}
</div>
{% endif %}
