<?php
if (!defined('FLUIDFLOW_WEB')) {
    http_response_code(403);
    exit('Forbidden');
}

function fluidflow_load_config(): array
{
    static $cfg = null;
    if ($cfg !== null) {
        return $cfg;
    }
    $cfg = require __DIR__ . '/../config.php';
    foreach (['uploads', 'outputs', 'jobs'] as $sub) {
        $dir = $cfg['data_dir'] . '/' . $sub;
        if (!is_dir($dir)) {
            @mkdir($dir, 0775, true);
        }
    }
    return $cfg;
}

function fluidflow_validate_id(string $id): bool
{
    return preg_match('/^[a-zA-Z0-9_-]{4,64}$/', $id) === 1;
}

function fluidflow_is_video_file(string $path, array $cfg): bool
{
    $ext = strtolower(pathinfo($path, PATHINFO_EXTENSION));
    return in_array($ext, $cfg['allowed_extensions'], true);
}

function fluidflow_is_under_roots(string $realPath, array $roots): bool
{
    foreach ($roots as $root) {
        $realRoot = realpath($root);
        if ($realRoot === false) {
            continue;
        }
        if ($realPath === $realRoot) {
            return true;
        }
        $prefix = rtrim($realRoot, DIRECTORY_SEPARATOR) . DIRECTORY_SEPARATOR;
        if (str_starts_with($realPath, $prefix)) {
            return true;
        }
    }
    return false;
}

function fluidflow_expand_video_paths(array $paths, array $cfg, int $maxDepth = 3): array
{
    $results = [];
    $seen = [];

    $walk = function (string $p, int $depth) use (&$walk, &$results, &$seen, $cfg, $maxDepth): void {
        if ($p === '' || $depth > $maxDepth || !file_exists($p)) {
            return;
        }
        $real = realpath($p);
        if ($real === false || !fluidflow_is_under_roots($real, $cfg['local_browse_roots'])) {
            return;
        }
        if (is_dir($real)) {
            $entries = @scandir($real);
            if ($entries === false) {
                return;
            }
            sort($entries, SORT_NATURAL | SORT_FLAG_CASE);
            foreach ($entries as $entry) {
                if ($entry === '.' || $entry === '..' || str_starts_with($entry, '.')) {
                    continue;
                }
                $walk($real . DIRECTORY_SEPARATOR . $entry, $depth + 1);
            }
        } elseif (is_file($real) && fluidflow_is_video_file($real, $cfg)) {
            if (!isset($seen[$real])) {
                $seen[$real] = true;
                $results[] = $real;
            }
        }
    };

    foreach ($paths as $p) {
        $walk((string)$p, 0);
    }
    return $results;
}

function fluidflow_atomic_write_json(string $path, array $data): void
{
    $dir = dirname($path);
    if (!is_dir($dir)) {
        @mkdir($dir, 0775, true);
    }
    $tmp = $path . '.tmp.' . getmypid();
    file_put_contents($tmp, json_encode($data, JSON_UNESCAPED_SLASHES));
    rename($tmp, $path);
}

function fluidflow_read_json_file(string $path): ?array
{
    if (!is_file($path)) {
        return null;
    }
    $raw = @file_get_contents($path);
    if ($raw === false || $raw === '') {
        return null;
    }
    $decoded = json_decode($raw, true);
    return is_array($decoded) ? $decoded : null;
}

function fluidflow_is_pid_alive(?int $pid): bool
{
    if ($pid === null || $pid <= 0) {
        return false;
    }
    if (function_exists('posix_kill')) {
        return @posix_kill($pid, 0);
    }
    return is_dir('/proc/' . $pid);
}

function fluidflow_kill_pid(?int $pid): bool
{
    if (!fluidflow_is_pid_alive($pid)) {
        return false;
    }
    if (function_exists('posix_kill')) {
        return @posix_kill($pid, 15); // SIGTERM
    }
    @exec('kill -TERM ' . (int)$pid . ' 2>/dev/null', $out, $code);
    return $code === 0;
}

function fluidflow_default_detection_options(): array
{
    return [
        'exactDupThreshold' => 0.5,
        'cutThreshold' => 50.0,
        'colorCutThreshold' => 0.25,
        'colorCutJump' => 2.5,
        'residualCutThreshold' => 20.0,
        'residualCutJump' => 4.0,
        'taktWindow' => 8,
        'taktCleanThreshold' => 0.25,
        'snapThreshold' => 0.25,
        'freezeLength' => 3,
        'protectFreezes' => true,
    ];
}

function fluidflow_default_overrides(): array
{
    return [
        'disabledShotIds' => [],
        'disabledFrameIndices' => [],
    ];
}

function fluidflow_job_path(string $jobId, array $cfg, string $suffix = '.json'): string
{
    return $cfg['data_dir'] . '/jobs/' . $jobId . $suffix;
}

function fluidflow_read_job(string $jobId, array $cfg, bool $includePayloads = true): ?array
{
    if (!fluidflow_validate_id($jobId)) {
        return null;
    }
    $jobFile = fluidflow_job_path($jobId, $cfg, '.json');
    $job = fluidflow_read_json_file($jobFile);
    if ($job === null) {
        return null;
    }

    $statusName = $job['status'] ?? 'queued';
    if ($statusName === 'analyzing' || $statusName === 'rendering') {
        $st = fluidflow_read_json_file(fluidflow_job_path($jobId, $cfg, '.status.json'));
        if ($st !== null) {
            $job['progress'] = (float)($st['progress'] ?? ($job['progress'] ?? 0));
            $job['progressDetail'] = (string)($st['detail'] ?? ($job['progressDetail'] ?? ''));
        }
        $pid = isset($job['pid']) ? (int)$job['pid'] : null;
        if ($pid !== null && !fluidflow_is_pid_alive($pid)) {
            // Worker exited unexpectedly without updating job JSON
            $logTail = '';
            $logFile = fluidflow_job_path($jobId, $cfg, '.log');
            if (is_file($logFile)) {
                $logTail = trim((string)@file_get_contents($logFile));
                if (strlen($logTail) > 500) {
                    $logTail = substr($logTail, -500);
                }
            }
            $job['status'] = 'error';
            $job['pid'] = null;
            $job['error'] = $logTail !== '' ? $logTail : 'Worker process exited unexpectedly.';
            fluidflow_atomic_write_json($jobFile, $job);
        }
    }

    if ($includePayloads) {
        $job['analysis'] = fluidflow_read_json_file(fluidflow_job_path($jobId, $cfg, '.analysis.json'));
        $job['verification'] = fluidflow_read_json_file(fluidflow_job_path($jobId, $cfg, '.verification.json'));
    }

    return $job;
}

function fluidflow_list_jobs(array $cfg): array
{
    $jobsDir = $cfg['data_dir'] . '/jobs';
    $files = glob($jobsDir . '/*.json') ?: [];
    $jobs = [];
    foreach ($files as $f) {
        $base = basename($f);
        if (str_contains($base, '.status.') || str_contains($base, '.analysis.') || str_contains($base, '.verification.') || str_contains($base, '.export.') || str_contains($base, '.options.') || str_contains($base, '.overrides.')) {
            continue;
        }
        $jobId = basename($base, '.json');
        $job = fluidflow_read_job($jobId, $cfg, true);
        if ($job !== null) {
            $jobs[] = $job;
        }
    }
    usort($jobs, fn(array $a, array $b) => ($a['createdAt'] ?? 0) <=> ($b['createdAt'] ?? 0));
    return $jobs;
}

function fluidflow_create_job(string $filePath, string $source, array $cfg): array
{
    $jobId = 'job-' . bin2hex(random_bytes(6));
    $now = microtime(true);
    $job = [
        'id' => $jobId,
        'path' => $filePath,
        'fileName' => basename($filePath),
        'source' => $source,
        'status' => 'queued',
        'progress' => 0.0,
        'progressDetail' => 'Queued…',
        'pid' => null,
        'detectionOptions' => fluidflow_default_detection_options(),
        'overrides' => fluidflow_default_overrides(),
        'error' => null,
        'createdAt' => $now,
        'updatedAt' => $now,
    ];
    fluidflow_atomic_write_json(fluidflow_job_path($jobId, $cfg, '.json'), $job);
    return $job;
}

function fluidflow_spawn_worker(string $jobId, string $action, array $cfg, ?array $exportOptions = null): array
{
    $jobFile = fluidflow_job_path($jobId, $cfg, '.json');
    $job = fluidflow_read_json_file($jobFile);
    if ($job === null) {
        throw new RuntimeException('Job not found.');
    }

    if (!empty($job['pid']) && fluidflow_is_pid_alive((int)$job['pid'])) {
        throw new RuntimeException('Job is already running.');
    }

    $statusFile = fluidflow_job_path($jobId, $cfg, '.status.json');
    $logFile = fluidflow_job_path($jobId, $cfg, '.log');
    $exportFile = fluidflow_job_path($jobId, $cfg, '.export.json');

    $job['status'] = $action === 'analyze' ? 'analyzing' : 'rendering';
    $job['progress'] = 0.02;
    $job['progressDetail'] = $action === 'analyze' ? 'Analyzing clip…' : 'Interpolating frames…';
    $job['error'] = null;
    if ($action === 'analyze') {
        @unlink(fluidflow_job_path($jobId, $cfg, '.verification.json'));
    }
    fluidflow_atomic_write_json($statusFile, [
        'stage' => $action === 'analyze' ? 'analyzing' : 'rendering',
        'progress' => 0.02,
        'detail' => $job['progressDetail'],
        'updatedAt' => microtime(true),
    ]);

    $cmd = sprintf(
        'PYTHONPATH=%s %s %s --job-file %s --action %s',
        escapeshellarg($cfg['repo_root']),
        escapeshellarg($cfg['python_bin']),
        escapeshellarg($cfg['worker_path']),
        escapeshellarg($jobFile),
        escapeshellarg($action)
    );

    if ($action === 'render') {
        fluidflow_atomic_write_json($exportFile, $exportOptions ?? []);
        $cmd .= ' --export-file ' . escapeshellarg($exportFile);
    }

    $fullCmd = $cmd . ' </dev/null >>' . escapeshellarg($logFile) . ' 2>&1 & echo $!';
    $out = [];
    @exec($fullCmd, $out, $code);
    if ($code !== 0 || empty($out[0]) || !ctype_digit(trim($out[0]))) {
        $job['status'] = 'error';
        $job['error'] = 'Failed to start background worker.';
        fluidflow_atomic_write_json($jobFile, $job);
        throw new RuntimeException('Failed to start background worker.');
    }

    $job['pid'] = (int)trim($out[0]);
    $job['updatedAt'] = microtime(true);
    fluidflow_atomic_write_json($jobFile, $job);

    return fluidflow_read_job($jobId, $cfg, true) ?? $job;
}

function fluidflow_run_cli(array $args, array $cfg): string
{
    $escaped = array_map('escapeshellarg', $args);
    $cmd = sprintf(
        'PYTHONPATH=%s %s %s %s',
        escapeshellarg($cfg['repo_root']),
        escapeshellarg($cfg['python_bin']),
        escapeshellarg($cfg['cli_path']),
        implode(' ', $escaped)
    );
    $descriptors = [
        0 => ['pipe', 'r'],
        1 => ['pipe', 'w'],
        2 => ['pipe', 'w'],
    ];
    $proc = proc_open($cmd, $descriptors, $pipes, $cfg['repo_root']);
    if (!is_resource($proc)) {
        throw new RuntimeException('Failed to run fluidflow_cli.py');
    }
    fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]);
    $stderr = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $exitCode = proc_close($proc);
    if ($exitCode !== 0) {
        throw new RuntimeException(trim((string)$stderr) ?: "CLI failed with code $exitCode");
    }
    return (string)$stdout;
}
