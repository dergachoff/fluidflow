<?php
declare(strict_types=1);

define('FLUIDFLOW_WEB', true);
require_once __DIR__ . '/lib/jobs.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

function api_json_response(array $data, int $status = 200): never
{
    http_response_code($status);
    echo json_encode($data, JSON_UNESCAPED_SLASHES);
    exit;
}

function api_read_json_body(): array
{
    $raw = file_get_contents('php://input');
    if ($raw === false || trim($raw) === '') {
        return [];
    }
    $decoded = json_decode($raw, true);
    if (!is_array($decoded)) {
        throw new RuntimeException('Invalid JSON request body.');
    }
    return $decoded;
}

try {
    $cfg = fluidflow_load_config();
    $action = (string)($_GET['action'] ?? '');

    switch ($action) {
        case 'capabilities': {
            $rifePath = isset($_GET['rifePath']) ? trim((string)$_GET['rifePath']) : '';
            $cliArgs = ['capabilities'];
            if ($rifePath !== '') {
                $cliArgs[] = '--rife-path';
                $cliArgs[] = $rifePath;
            }
            $out = fluidflow_run_cli($cliArgs, $cfg);
            $caps = json_decode($out, true);
            if (!is_array($caps)) {
                throw new RuntimeException('Invalid capabilities JSON from CLI.');
            }
            api_json_response([
                'ok' => true,
                'capabilities' => $caps,
                'ui' => [
                    'allowLocalBrowse' => (bool)$cfg['allow_local_browse'],
                    'chunkSize' => (int)$cfg['chunk_size'],
                    'browseRoots' => $cfg['allow_local_browse'] ? $cfg['local_browse_roots'] : [],
                    'allowedExtensions' => $cfg['allowed_extensions'],
                ],
            ]);
        }

        case 'jobs': {
            api_json_response([
                'ok' => true,
                'jobs' => fluidflow_list_jobs($cfg),
            ]);
        }

        case 'job': {
            $jobId = (string)($_GET['id'] ?? '');
            $job = fluidflow_read_job($jobId, $cfg, true);
            if ($job === null) {
                api_json_response(['ok' => false, 'error' => 'Job not found.'], 404);
            }
            api_json_response(['ok' => true, 'job' => $job]);
        }

        case 'upload_init': {
            $body = api_read_json_body();
            $origName = basename((string)($body['fileName'] ?? ''));
            $fileSize = (int)($body['fileSize'] ?? 0);
            if ($origName === '' || !fluidflow_is_video_file($origName, $cfg)) {
                api_json_response(['ok' => false, 'error' => 'Unsupported video file extension.'], 400);
            }
            $safeName = preg_replace('/[^a-zA-Z0-9._-]+/', '_', $origName) ?: 'clip.mp4';
            $uploadId = 'up-' . bin2hex(random_bytes(8));
            $destPath = $cfg['data_dir'] . '/uploads/' . $uploadId . '_' . $safeName;
            $metaPath = $cfg['data_dir'] . '/uploads/' . $uploadId . '.meta.json';

            $fh = fopen($destPath, 'wb');
            if ($fh === false) {
                throw new RuntimeException('Cannot create upload file.');
            }
            fclose($fh);

            fluidflow_atomic_write_json($metaPath, [
                'uploadId' => $uploadId,
                'fileName' => $origName,
                'destPath' => $destPath,
                'expectedSize' => $fileSize,
                'createdAt' => microtime(true),
            ]);

            api_json_response([
                'ok' => true,
                'uploadId' => $uploadId,
                'chunkSize' => (int)$cfg['chunk_size'],
            ]);
        }

        case 'upload_chunk': {
            $uploadId = (string)($_GET['uploadId'] ?? '');
            $offset = isset($_GET['offset']) ? (int)$_GET['offset'] : -1;
            if (!fluidflow_validate_id($uploadId) || $offset < 0) {
                api_json_response(['ok' => false, 'error' => 'Invalid uploadId or offset.'], 400);
            }
            $metaPath = $cfg['data_dir'] . '/uploads/' . $uploadId . '.meta.json';
            $meta = fluidflow_read_json_file($metaPath);
            if ($meta === null || !is_file((string)$meta['destPath'])) {
                api_json_response(['ok' => false, 'error' => 'Upload session not found.'], 404);
            }
            $chunk = file_get_contents('php://input');
            if ($chunk === false) {
                throw new RuntimeException('Failed to read chunk data.');
            }
            $fh = fopen((string)$meta['destPath'], 'r+b');
            if ($fh === false) {
                throw new RuntimeException('Cannot open upload file for writing.');
            }
            fseek($fh, $offset);
            $written = fwrite($fh, $chunk);
            fclose($fh);
            if ($written === false) {
                throw new RuntimeException('Failed to write upload chunk.');
            }
            api_json_response(['ok' => true, 'received' => $written]);
        }

        case 'upload_complete': {
            $body = api_read_json_body();
            $uploadId = (string)($body['uploadId'] ?? '');
            if (!fluidflow_validate_id($uploadId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid uploadId.'], 400);
            }
            $metaPath = $cfg['data_dir'] . '/uploads/' . $uploadId . '.meta.json';
            $meta = fluidflow_read_json_file($metaPath);
            if ($meta === null || !is_file((string)$meta['destPath'])) {
                api_json_response(['ok' => false, 'error' => 'Upload session not found.'], 404);
            }
            $destPath = (string)$meta['destPath'];
            $expected = (int)($meta['expectedSize'] ?? 0);
            clearstatcache(true, $destPath);
            $actual = filesize($destPath);
            if ($expected > 0 && $actual !== $expected) {
                api_json_response([
                    'ok' => false,
                    'error' => "Upload size mismatch (expected $expected, got $actual).",
                ], 400);
            }
            @unlink($metaPath);

            $job = fluidflow_create_job($destPath, 'upload', $cfg);
            // Keep original display name for uploaded files
            $job['fileName'] = (string)$meta['fileName'];
            fluidflow_atomic_write_json(fluidflow_job_path($job['id'], $cfg, '.json'), $job);

            $started = fluidflow_spawn_worker($job['id'], 'analyze', $cfg);
            api_json_response(['ok' => true, 'job' => $started]);
        }

        case 'browse': {
            if (!$cfg['allow_local_browse']) {
                api_json_response(['ok' => false, 'error' => 'Local filesystem browsing is disabled.'], 403);
            }
            $roots = $cfg['local_browse_roots'];
            if (empty($roots)) {
                api_json_response(['ok' => false, 'error' => 'No browse roots configured.'], 400);
            }
            $reqDir = isset($_GET['dir']) && trim((string)$_GET['dir']) !== ''
                ? (string)$_GET['dir']
                : $roots[0];
            $realDir = realpath($reqDir);
            if ($realDir === false || !is_dir($realDir) || !fluidflow_is_under_roots($realDir, $roots)) {
                api_json_response(['ok' => false, 'error' => 'Directory not allowed or not found.'], 403);
            }

            $parentDir = dirname($realDir);
            $parent = ($parentDir !== $realDir && fluidflow_is_under_roots($parentDir, $roots))
                ? $parentDir
                : null;

            $entries = @scandir($realDir);
            if ($entries === false) {
                throw new RuntimeException('Cannot read directory.');
            }
            sort($entries, SORT_NATURAL | SORT_FLAG_CASE);

            $dirs = [];
            $files = [];
            foreach ($entries as $entry) {
                if ($entry === '.' || $entry === '..' || str_starts_with($entry, '.')) {
                    continue;
                }
                $full = $realDir . DIRECTORY_SEPARATOR . $entry;
                if (is_dir($full)) {
                    $dirs[] = ['name' => $entry, 'path' => $full];
                } elseif (is_file($full) && fluidflow_is_video_file($full, $cfg)) {
                    $files[] = [
                        'name' => $entry,
                        'path' => $full,
                        'size' => (int)@filesize($full),
                    ];
                }
            }

            api_json_response([
                'ok' => true,
                'dir' => $realDir,
                'parent' => $parent,
                'roots' => $roots,
                'dirs' => $dirs,
                'files' => $files,
            ]);
        }

        case 'add_local': {
            if (!$cfg['allow_local_browse']) {
                api_json_response(['ok' => false, 'error' => 'Local filesystem browsing is disabled.'], 403);
            }
            $body = api_read_json_body();
            $rawPaths = is_array($body['paths'] ?? null) ? $body['paths'] : [];
            $expanded = fluidflow_expand_video_paths($rawPaths, $cfg, 3);
            if (empty($expanded)) {
                api_json_response(['ok' => false, 'error' => 'No supported video files found.'], 400);
            }

            $existingJobs = fluidflow_list_jobs($cfg);
            $byPath = [];
            foreach ($existingJobs as $ej) {
                $byPath[(string)$ej['path']] = $ej;
            }

            $outJobs = [];
            foreach ($expanded as $videoPath) {
                if (isset($byPath[$videoPath])) {
                    $outJobs[] = $byPath[$videoPath];
                    continue;
                }
                $job = fluidflow_create_job($videoPath, 'local', $cfg);
                $started = fluidflow_spawn_worker($job['id'], 'analyze', $cfg);
                $outJobs[] = $started;
            }

            api_json_response(['ok' => true, 'jobs' => $outJobs]);
        }

        case 'analyze': {
            $body = api_read_json_body();
            $jobId = (string)($body['jobId'] ?? '');
            if (!fluidflow_validate_id($jobId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid jobId.'], 400);
            }
            $jobFile = fluidflow_job_path($jobId, $cfg, '.json');
            $job = fluidflow_read_json_file($jobFile);
            if ($job === null) {
                api_json_response(['ok' => false, 'error' => 'Job not found.'], 404);
            }
            if (is_array($body['detectionOptions'] ?? null)) {
                $job['detectionOptions'] = $body['detectionOptions'];
            }
            if (is_array($body['overrides'] ?? null)) {
                $job['overrides'] = $body['overrides'];
            }
            fluidflow_atomic_write_json($jobFile, $job);
            $started = fluidflow_spawn_worker($jobId, 'analyze', $cfg);
            api_json_response(['ok' => true, 'job' => $started]);
        }

        case 'recompute': {
            $body = api_read_json_body();
            $jobId = (string)($body['jobId'] ?? '');
            if (!fluidflow_validate_id($jobId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid jobId.'], 400);
            }
            $jobFile = fluidflow_job_path($jobId, $cfg, '.json');
            $analysisFile = fluidflow_job_path($jobId, $cfg, '.analysis.json');
            $job = fluidflow_read_json_file($jobFile);
            if ($job === null || !is_file($analysisFile)) {
                api_json_response(['ok' => false, 'error' => 'Analysis not found for job.'], 404);
            }

            $opts = is_array($body['detectionOptions'] ?? null)
                ? $body['detectionOptions']
                : ($job['detectionOptions'] ?? fluidflow_default_detection_options());
            $ovrs = is_array($body['overrides'] ?? null)
                ? $body['overrides']
                : ($job['overrides'] ?? fluidflow_default_overrides());

            $optsFile = fluidflow_job_path($jobId, $cfg, '.options.json');
            $ovrsFile = fluidflow_job_path($jobId, $cfg, '.overrides.json');
            fluidflow_atomic_write_json($optsFile, $opts);
            fluidflow_atomic_write_json($ovrsFile, $ovrs);

            fluidflow_run_cli([
                'recompute',
                '--analysis',
                $analysisFile,
                '--options-file',
                $optsFile,
                '--overrides-file',
                $ovrsFile,
                '--out',
                $analysisFile,
            ], $cfg);

            @unlink(fluidflow_job_path($jobId, $cfg, '.verification.json'));
            $job['detectionOptions'] = $opts;
            $job['overrides'] = $ovrs;
            $job['status'] = 'ready';
            $job['progress'] = 1.0;
            $job['progressDetail'] = 'Ready';
            $job['error'] = null;
            $job['updatedAt'] = microtime(true);
            fluidflow_atomic_write_json($jobFile, $job);

            api_json_response(['ok' => true, 'job' => fluidflow_read_job($jobId, $cfg, true)]);
        }

        case 'render': {
            $body = api_read_json_body();
            $jobId = (string)($body['jobId'] ?? '');
            if (!fluidflow_validate_id($jobId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid jobId.'], 400);
            }
            $analysisFile = fluidflow_job_path($jobId, $cfg, '.analysis.json');
            if (!is_file($analysisFile)) {
                api_json_response(['ok' => false, 'error' => 'Clip must be analyzed before rendering.'], 400);
            }
            $exportOptions = is_array($body['exportOptions'] ?? null) ? $body['exportOptions'] : [];
            $started = fluidflow_spawn_worker($jobId, 'render', $cfg, $exportOptions);
            api_json_response(['ok' => true, 'job' => $started]);
        }

        case 'cancel': {
            $body = api_read_json_body();
            $jobId = (string)($body['jobId'] ?? '');
            if (!fluidflow_validate_id($jobId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid jobId.'], 400);
            }
            $job = fluidflow_read_job($jobId, $cfg, false);
            if ($job === null) {
                api_json_response(['ok' => false, 'error' => 'Job not found.'], 404);
            }
            $pid = isset($job['pid']) ? (int)$job['pid'] : null;
            $cancelled = fluidflow_kill_pid($pid);
            api_json_response(['ok' => true, 'cancelled' => $cancelled]);
        }

        case 'remove': {
            $body = api_read_json_body();
            $jobId = (string)($body['jobId'] ?? '');
            if (!fluidflow_validate_id($jobId)) {
                api_json_response(['ok' => false, 'error' => 'Invalid jobId.'], 400);
            }
            $job = fluidflow_read_job($jobId, $cfg, true);
            if ($job !== null) {
                if (!empty($job['pid'])) {
                    fluidflow_kill_pid((int)$job['pid']);
                    usleep(100_000);
                }
                if (($job['source'] ?? '') === 'upload') {
                    $uploadsRoot = realpath($cfg['data_dir'] . '/uploads');
                    $outputsRoot = realpath($cfg['data_dir'] . '/outputs');
                    $srcReal = realpath((string)($job['path'] ?? ''));
                    if ($uploadsRoot !== false && $srcReal !== false && str_starts_with($srcReal, $uploadsRoot . DIRECTORY_SEPARATOR)) {
                        @unlink($srcReal);
                    }
                    $outPath = $job['verification']['outputPath'] ?? null;
                    if (is_string($outPath)) {
                        $outReal = realpath($outPath);
                        if ($outputsRoot !== false && $outReal !== false && str_starts_with($outReal, $outputsRoot . DIRECTORY_SEPARATOR)) {
                            @unlink($outReal);
                        }
                    }
                }
            }
            foreach (['.json', '.status.json', '.analysis.json', '.verification.json', '.export.json', '.options.json', '.overrides.json', '.log'] as $suf) {
                @unlink(fluidflow_job_path($jobId, $cfg, $suf));
            }
            api_json_response(['ok' => true]);
        }

        default:
            api_json_response(['ok' => false, 'error' => 'Unknown action.'], 400);
    }
} catch (Throwable $e) {
    api_json_response(['ok' => false, 'error' => $e->getMessage()], 500);
}
