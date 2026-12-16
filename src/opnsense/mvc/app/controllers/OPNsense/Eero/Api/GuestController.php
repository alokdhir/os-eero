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
 * The eero guest network (ACL page-eero-guest): turn it on or off, rename it, set its password, and show the
 * password (for the page's QR code). The GUI user is passed on, and units.py logs who asked for what; the password
 * itself is never logged or cached.
 */
class GuestController extends ApiControllerBase
{
    /** enabled (1 or 0), name, password (empty: keep it). */
    public function setAction()
    {
        if (!$this->request->isPost()) {
            return ['result' => 'failed'];
        }
        $on = (string)$this->request->getPost('enabled', null, '') === '1' ? 'on' : 'off';
        $name = trim((string)$this->request->getPost('name', null, ''));
        $password = (string)$this->request->getPost('password', null, '');
        if ($name === '' || strlen($name) > 32) {
            return ['result' => 'failed', 'message' => gettext('Enter a Wi-Fi name of 1 to 32 characters.')];
        }
        if ($password !== '' && !preg_match('/^[\x20-\x7e]{8,63}$/', $password)) {
            return ['result' => 'failed', 'message' => gettext(
                'The password must be 8 to 63 characters: letters, digits, spaces and punctuation, no accents.'
            )];
        }
        return $this->run('eero guest', [$on, $name, $password, $this->getUserName()]);
    }

    /** The current password, asked of eero (POST: it is a secret, and the request is logged). */
    public function passwordAction()
    {
        if (!$this->request->isPost()) {
            return ['result' => 'failed'];
        }
        return $this->run('eero guestpassword', [$this->getUserName()]);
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
