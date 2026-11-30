<?php

/*
 * Copyright (C) 2026 Alok K. Dhir
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

namespace OPNsense\Eero\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;

/**
 * Changes to eero clients: pausing and resuming a client's internet (ACL page-eero-clients). The GUI user is
 * passed on, and units.py logs who asked for what.
 */
class ClientsController extends ApiControllerBase
{
    private const MAC = '/^[0-9a-f]{2}(:[0-9a-f]{2}){5}$/';

    /** Pause (paused=1) or resume (paused=0) a client's internet. It stays connected to its unit. */
    public function pauseAction()
    {
        if (!$this->request->isPost()) {
            return ['result' => 'failed'];
        }
        $mac = strtolower((string)$this->request->getPost('mac', null, ''));
        if (!preg_match(self::MAC, $mac)) {
            return ['result' => 'failed', 'message' => gettext('Unknown client.')];
        }
        $on = (string)$this->request->getPost('paused', null, '') === '1' ? 'on' : 'off';
        return $this->run('eero pause', [$mac, $on, $this->getUserName()]);
    }

    private function run($action, array $params)
    {
        $result = json_decode(trim((new Backend())->configdpRun($action, $params) ?? ''), true);
        if (!is_array($result)) {
            return ['result' => 'failed', 'message' => gettext('No answer from the eero service.')];
        }
        return $result;
    }
}
