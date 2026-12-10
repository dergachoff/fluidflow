<?php
if (!defined('FLUIDFLOW_WEB')) {
    http_response_code(403);
    exit('Forbidden');
}

$repoRoot = realpath(__DIR__ . '/..');
$homeDir = getenv('HOME') ?: '/home';
$browseRoots = [];
foreach ([$homeDir, $repoRoot] as $cand) {
    $real = realpath($cand);
    if ($real !== false && is_dir($real) && !in_array($real, $browseRoots, true)) {
        $browseRoots[] = $real;
    }
}

$config = [
    'python_bin' => 'python3',
    'repo_root' => $repoRoot,
    'cli_path' => $repoRoot . '/fluidflow_cli.py',
    'worker_path' => $repoRoot . '/fluidflow_worker.py',
    'data_dir' => $repoRoot . '/data',
    'allow_local_browse' => true,
    'local_browse_roots' => $browseRoots,
    'chunk_size' => 786432, // 768 KB per chunk (fits under default PHP 2M / Nginx 1M limits)
    'allowed_extensions' => ['mp4', 'mov', 'm4v', 'mkv', 'webm', 'avi'],
];

$localConfig = __DIR__ . '/config.local.php';
if (is_file($localConfig)) {
    $override = require $localConfig;
    if (is_array($override)) {
        $config = array_merge($config, $override);
    }
}

return $config;
