<?php
declare(strict_types=1);

define('FLUIDFLOW_WEB', true);
require_once __DIR__ . '/lib/jobs.php';

$cfg = fluidflow_load_config();
$jobId = (string)($_GET['jobId'] ?? '');
$variant = (string)($_GET['variant'] ?? 'source');
$download = isset($_GET['download']) && $_GET['download'] === '1';

if (!fluidflow_validate_id($jobId) || ($variant !== 'source' && $variant !== 'output')) {
    http_response_code(400);
    exit('Bad request');
}

$job = fluidflow_read_job($jobId, $cfg, true);
if ($job === null) {
    http_response_code(404);
    exit('Job not found');
}

$filePath = $variant === 'output'
    ? ($job['verification']['outputPath'] ?? '')
    : ($job['path'] ?? '');

if (!is_string($filePath) || $filePath === '' || !is_file($filePath)) {
    http_response_code(404);
    exit('Media file not found');
}

$fileSize = filesize($filePath);
if ($fileSize === false) {
    http_response_code(500);
    exit('Cannot stat media file');
}

$ext = strtolower(pathinfo($filePath, PATHINFO_EXTENSION));
$mime = match ($ext) {
    'mov' => 'video/quicktime',
    'webm' => 'video/webm',
    'mkv' => 'video/x-matroska',
    'avi' => 'video/x-msvideo',
    default => 'video/mp4',
};

$downloadName = $variant === 'output'
    ? basename($filePath)
    : (string)($job['fileName'] ?? basename($filePath));
$downloadName = str_replace(['"', "\r", "\n"], '_', $downloadName);

@set_time_limit(0);
while (ob_get_level() > 0) {
    ob_end_clean();
}

$rangeHeader = $_SERVER['HTTP_RANGE'] ?? null;
$start = 0;
$end = $fileSize - 1;
$isRange = false;

if (is_string($rangeHeader) && $rangeHeader !== '') {
    if (!preg_match('/^bytes=(\d*)-(\d*)$/', trim($rangeHeader), $m)) {
        header('HTTP/1.1 416 Range Not Satisfiable');
        header("Content-Range: bytes */$fileSize");
        exit;
    }
    if ($m[1] !== '' && $m[2] !== '') {
        $start = (int)$m[1];
        $end = min((int)$m[2], $fileSize - 1);
    } elseif ($m[1] !== '') {
        $start = (int)$m[1];
    } elseif ($m[2] !== '') {
        $suffixLen = (int)$m[2];
        $start = max(0, $fileSize - $suffixLen);
    }

    if ($fileSize === 0 || $start >= $fileSize || $end < $start) {
        header('HTTP/1.1 416 Range Not Satisfiable');
        header("Content-Range: bytes */$fileSize");
        exit;
    }
    $isRange = true;
}

$length = $fileSize > 0 ? ($end - $start + 1) : 0;

if ($isRange) {
    header('HTTP/1.1 206 Partial Content');
    header("Content-Range: bytes $start-$end/$fileSize");
} else {
    header('HTTP/1.1 200 OK');
}

header("Content-Type: $mime");
header("Content-Length: $length");
header('Accept-Ranges: bytes');
header('Cache-Control: no-store');

if ($download) {
    header('Content-Disposition: attachment; filename="' . $downloadName . '"');
}

$fh = fopen($filePath, 'rb');
if ($fh === false) {
    http_response_code(500);
    exit('Cannot open media file');
}

if ($start > 0) {
    fseek($fh, $start);
}

$remaining = $length;
$chunkSize = 65536;
while ($remaining > 0 && !feof($fh)) {
    if (connection_aborted()) {
        break;
    }
    $readLen = min($chunkSize, $remaining);
    $buf = fread($fh, $readLen);
    if ($buf === false || $buf === '') {
        break;
    }
    echo $buf;
    flush();
    $remaining -= strlen($buf);
}

fclose($fh);
