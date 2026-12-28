<?php
declare(strict_types=1);

function envv(string $key, string $default = ''): string {
    $v = getenv($key);
    return ($v === false || $v === '') ? $default : $v;
}

function db(): PDO {
    static $pdo = null;
    if ($pdo instanceof PDO) { return $pdo; }
    $dsn = sprintf('mysql:host=%s;port=%s;dbname=%s;charset=utf8mb4', envv('MYSQL_HOST', 'mysql'), envv('MYSQL_PORT', '3306'), envv('MYSQL_DATABASE', 'quayslot_legacy'));
    $pdo = new PDO($dsn, envv('MYSQL_USER', 'quayslot'), envv('MYSQL_PASSWORD', 'quayslot'), [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_TIMEOUT => 5,
    ]);
    return $pdo;
}

function now_iso(): string {
    return gmdate('Y-m-d\TH:i:s\Z');
}

function seed_data(): array {
    $path = envv('LEGACY_SEED', '/var/www/seed.json');
    $raw = file_get_contents($path);
    if ($raw === false) { throw new RuntimeException('seed file missing: ' . $path); }
    $data = json_decode($raw, true);
    if (!is_array($data)) { throw new RuntimeException('seed file invalid'); }
    return $data;
}

function create_tables(): void {
    $pdo = db();
    $pdo->exec("CREATE TABLE IF NOT EXISTS legacy_state (id INT PRIMARY KEY, phase VARCHAR(16) NOT NULL, fault_remaining INT NOT NULL DEFAULT 0, seeded_at VARCHAR(32) NOT NULL) ENGINE=InnoDB");
    $pdo->exec("CREATE TABLE IF NOT EXISTS legacy_reservations (reservation_id VARCHAR(64) PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, container_no VARCHAR(64) NOT NULL, cargo_class VARCHAR(16) NOT NULL, window_id VARCHAR(64) NOT NULL, service_date DATE NOT NULL, status VARCHAR(16) NOT NULL, updated_at VARCHAR(32) NOT NULL, INDEX ix_legacy_tenant (tenant_id)) ENGINE=InnoDB");
    $pdo->exec("CREATE TABLE IF NOT EXISTS legacy_events (event_id VARCHAR(160) PRIMARY KEY, request_id VARCHAR(160) NOT NULL, op VARCHAR(64) NOT NULL, payload LONGTEXT NOT NULL, created_at VARCHAR(32) NOT NULL) ENGINE=InnoDB");
    $pdo->exec("CREATE TABLE IF NOT EXISTS legacy_idempotency (request_id VARCHAR(160) PRIMARY KEY, fingerprint VARCHAR(128) NOT NULL, response_json LONGTEXT NOT NULL, created_at VARCHAR(32) NOT NULL) ENGINE=InnoDB");
}

function apply_reservation_upsert(array $p): void {
    $pdo = db();
    $stmt = $pdo->prepare("INSERT INTO legacy_reservations(reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status, updated_at) VALUES (?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE tenant_id=VALUES(tenant_id), container_no=VALUES(container_no), cargo_class=VALUES(cargo_class), window_id=VALUES(window_id), service_date=VALUES(service_date), status=VALUES(status), updated_at=VALUES(updated_at)");
    $stmt->execute([$p['reservation_id'], $p['tenant_id'], $p['container_no'], $p['cargo_class'], $p['window_id'], $p['service_date'], $p['status'], now_iso()]);
}

function reset_legacy(): array {
    $pdo = db();
    $data = seed_data();
    $pdo->beginTransaction();
    try {
        $pdo->exec('DELETE FROM legacy_reservations');
        $pdo->exec('DELETE FROM legacy_events');
        $pdo->exec('DELETE FROM legacy_idempotency');
        $pdo->exec('DELETE FROM legacy_state');
        $ins = $pdo->prepare("INSERT INTO legacy_reservations(reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status, updated_at) VALUES (?,?,?,?,?,?,?,?)");
        $seedTime = $data['seed_time'];
        foreach ($data['initial_reservations'] as $r) {
            $ins->execute([$r['reservation_id'], $r['tenant_id'], $r['container_no'], $r['cargo_class'], $r['window_id'], $r['service_date'], $r['status'], $seedTime]);
        }
        $st = $pdo->prepare("INSERT INTO legacy_state(id, phase, fault_remaining, seeded_at) VALUES (1, 'dual', 0, ?)");
        $st->execute([$seedTime]);
        $pdo->commit();
    } catch (Throwable $e) {
        $pdo->rollBack();
        throw $e;
    }
    return ['reset' => true, 'reservations' => count($data['initial_reservations']), 'phase' => 'dual'];
}

function ensure_initialized(): void {
    create_tables();
    $st = db()->query('SELECT id FROM legacy_state WHERE id = 1');
    if ($st->fetch() === false) { reset_legacy(); }
}

function json_response(int $status, array $body): never {
    http_response_code($status);
    header('Content-Type: application/json');
    echo json_encode($body, JSON_UNESCAPED_SLASHES);
    exit;
}

function read_json(): array {
    $raw = file_get_contents('php://input');
    $data = json_decode($raw === false ? '' : $raw, true);
    return is_array($data) ? $data : [];
}

function require_fields(array $data, array $fields): void {
    foreach ($fields as $f) {
        if (!isset($data[$f]) || $data[$f] === '') { json_response(400, ['error' => 'MISSING_FIELD', 'field' => $f]); }
    }
}

try {
    ensure_initialized();
    $method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
    $path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/';
    $pdo = db();

    if ($method === 'GET' && $path === '/health') {
        $row = $pdo->query('SELECT phase FROM legacy_state WHERE id = 1')->fetch();
        json_response(200, ['status' => 'ok', 'service' => 'legacy', 'runtime' => PHP_VERSION, 'phase' => $row['phase'] ?? 'dual']);
    }

    if ($method === 'GET' && $path === '/legacy/state') {
        $row = $pdo->query('SELECT phase, fault_remaining FROM legacy_state WHERE id = 1')->fetch();
        json_response(200, ['phase' => $row['phase'], 'fault_remaining' => (int)$row['fault_remaining']]);
    }

    if ($method === 'GET' && $path === '/legacy/reservations') {
        $tenant = $_GET['tenant_id'] ?? '';
        if ($tenant === '') { json_response(400, ['error' => 'MISSING_TENANT']); }
        $st = $pdo->prepare('SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status FROM legacy_reservations WHERE tenant_id = ? ORDER BY reservation_id');
        $st->execute([$tenant]);
        json_response(200, ['reservations' => $st->fetchAll()]);
    }

    if ($method === 'POST' && $path === '/legacy/events') {
        $body = read_json();
        require_fields($body, ['event_id', 'request_id', 'op']);
        $payload = $body['payload'] ?? [];
        if (is_string($payload)) { $payload = json_decode($payload, true) ?: []; }
        $pdo->beginTransaction();
        try {
            $chk = $pdo->prepare('SELECT event_id FROM legacy_events WHERE event_id = ? FOR UPDATE');
            $chk->execute([$body['event_id']]);
            if ($chk->fetch() !== false) {
                $pdo->commit();
                json_response(200, ['applied' => false, 'duplicate' => true, 'event_id' => $body['event_id']]);
            }
            $fault = $pdo->query('SELECT fault_remaining FROM legacy_state WHERE id = 1 FOR UPDATE')->fetch();
            if ((int)($fault['fault_remaining'] ?? 0) > 0) {
                $pdo->prepare('UPDATE legacy_state SET fault_remaining = fault_remaining - 1 WHERE id = 1')->execute();
                $pdo->commit();
                json_response(503, ['error' => 'injected_fault']);
            }
            $ins = $pdo->prepare('INSERT INTO legacy_events(event_id, request_id, op, payload, created_at) VALUES (?,?,?,?,?)');
            $ins->execute([$body['event_id'], $body['request_id'], $body['op'], json_encode($payload), now_iso()]);
            if ($body['op'] === 'reservation_upsert') {
                require_fields($payload, ['reservation_id', 'tenant_id', 'container_no', 'cargo_class', 'window_id', 'service_date', 'status']);
                apply_reservation_upsert($payload);
            } elseif ($body['op'] === 'reservation_delete') {
                require_fields($payload, ['reservation_id']);
                $pdo->prepare('DELETE FROM legacy_reservations WHERE reservation_id = ?')->execute([$payload['reservation_id']]);
            } elseif ($body['op'] === 'phase_set') {
                require_fields($payload, ['phase']);
                $pdo->prepare('UPDATE legacy_state SET phase = ? WHERE id = 1')->execute([$payload['phase']]);
            }
            $pdo->commit();
        } catch (Throwable $e) {
            if ($pdo->inTransaction()) { $pdo->rollBack(); }
            throw $e;
        }
        json_response(200, ['applied' => true, 'duplicate' => false, 'event_id' => $body['event_id']]);
    }

    if ($method === 'POST' && $path === '/legacy/direct/reservations') {
        $body = read_json();
        require_fields($body, ['request_id', 'reservation_id', 'tenant_id', 'container_no', 'cargo_class', 'window_id', 'service_date', 'status']);
        $fp = hash('sha256', json_encode([$body['reservation_id'], $body['tenant_id'], $body['container_no'], $body['cargo_class'], $body['window_id'], $body['service_date'], $body['status']]));
        $pdo->beginTransaction();
        try {
            $chk = $pdo->prepare('SELECT fingerprint, response_json FROM legacy_idempotency WHERE request_id = ? FOR UPDATE');
            $chk->execute([$body['request_id']]);
            $hit = $chk->fetch();
            if ($hit !== false) {
                if ($hit['fingerprint'] !== $fp) { $pdo->rollBack(); json_response(409, ['error' => 'IDEMPOTENCY_CONFLICT']); }
                $pdo->commit();
                $resp = json_decode($hit['response_json'], true) ?: [];
                $resp['replayed'] = true;
                json_response(200, $resp);
            }
            $phase = $pdo->query('SELECT phase FROM legacy_state WHERE id = 1 FOR UPDATE')->fetch()['phase'];
            if ($phase === 'cutover') { $pdo->rollBack(); json_response(409, ['error' => 'LEGACY_READONLY']); }
            if ($body['status'] === 'active') {
                $c = $pdo->prepare("SELECT reservation_id FROM legacy_reservations WHERE tenant_id = ? AND container_no = ? AND status = 'active' AND reservation_id <> ?");
                $c->execute([$body['tenant_id'], $body['container_no'], $body['reservation_id']]);
                if ($c->fetch() !== false) { $pdo->rollBack(); json_response(409, ['error' => 'LEGACY_ACTIVE_CONFLICT']); }
            }
            apply_reservation_upsert($body);
            $resp = ['applied' => true, 'reservation_id' => $body['reservation_id'], 'request_id' => $body['request_id'], 'status' => $body['status']];
            $pdo->prepare('INSERT INTO legacy_idempotency(request_id, fingerprint, response_json, created_at) VALUES (?,?,?,?)')->execute([$body['request_id'], $fp, json_encode($resp), now_iso()]);
            $pdo->commit();
        } catch (Throwable $e) {
            if ($pdo->inTransaction()) { $pdo->rollBack(); }
            throw $e;
        }
        json_response(200, $resp);
    }

    if ($method === 'POST' && $path === '/legacy/admin/reset') {
        json_response(200, reset_legacy());
    }

    if ($method === 'POST' && $path === '/legacy/admin/fault') {
        $body = read_json();
        $n = isset($body['events_fail']) ? (int)$body['events_fail'] : 0;
        if ($n < 0) { json_response(400, ['error' => 'INVALID_FAULT']); }
        $pdo->prepare('UPDATE legacy_state SET fault_remaining = ? WHERE id = 1')->execute([$n]);
        json_response(200, ['fault_remaining' => $n]);
    }

    json_response(404, ['error' => 'NOT_FOUND', 'path' => $path]);
} catch (Throwable $e) {
    json_response(500, ['error' => 'LEGACY_ERROR', 'message' => $e->getMessage()]);
}
