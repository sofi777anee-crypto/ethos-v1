package ai.ethos.agent.runtime

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.app.PendingIntent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import ai.ethos.agent.R
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.zip.ZipInputStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.apache.commons.compress.archivers.tar.TarArchiveInputStream
import org.apache.commons.compress.compressors.gzip.GzipCompressorInputStream

enum class LocalRuntimePhase { STOPPED, PREPARING, INSTALLING, RUNNING, FAILED }

data class LocalRuntimeSnapshot(
    val phase: LocalRuntimePhase = LocalRuntimePhase.STOPPED,
    val message: String = "",
    val progress: Int = 0,
)

object LocalRuntimeState {
    private val mutable = MutableStateFlow(LocalRuntimeSnapshot())
    val value: StateFlow<LocalRuntimeSnapshot> = mutable.asStateFlow()

    internal fun set(phase: LocalRuntimePhase, message: String, progress: Int = 0) {
        mutable.value = LocalRuntimeSnapshot(phase, message, progress.coerceIn(0, 100))
    }
}

class LocalRuntimeService : Service() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var serverProcess: Process? = null
    private var setupProcess: Process? = null
    private var operation: kotlinx.coroutines.Job? = null
    @Volatile private var stopRequested = false
    private lateinit var rootfs: File
    private lateinit var runtimeLibs: File
    private lateinit var prootTemp: File
    private var intentProvider: String = "gemini"
    private var intentModel: String = "gemini-2.5-flash"
    private var intentApiKey: String = ""

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopRuntime()
                return START_NOT_STICKY
            }
            ACTION_START, null -> {
                stopRequested = false
                intentProvider = intent?.getStringExtra(EXTRA_PROVIDER).orEmpty().ifBlank { "gemini" }
                intentModel = intent?.getStringExtra(EXTRA_MODEL).orEmpty().ifBlank { "gemini-2.5-flash" }
                intentApiKey = intent?.getStringExtra(EXTRA_API_KEY).orEmpty()
                ensureNotificationChannel()
                startForeground(NOTIFICATION_ID, notification("Preparing local Ethos runtime"))
                if (operation?.isActive != true && serverProcess?.isAlive != true) {
                    operation = serviceScope.launch { prepareAndStart() }
                }
            }
        }
        return START_NOT_STICKY
    }

    private suspend fun prepareAndStart() {
        try {
            rootfs = File(filesDir, "local-runtime/ubuntu")
            runtimeLibs = File(filesDir, "local-runtime/libs").apply { mkdirs() }
            prootTemp = File(cacheDir, "proot-tmp").apply { mkdirs() }
            installRuntimeLibraries()
            if (!File(rootfs, "usr/bin/apt-get").isFile) installUbuntuBase()
            installServerSource()

            if (!File(rootfs, "usr/bin/python3").exists()) {
                LocalRuntimeState.set(LocalRuntimePhase.INSTALLING, "Installing Python in Ubuntu")
                updateNotification("Installing Python in Ubuntu")
                runProot(listOf("/usr/bin/apt-get", "update"), timeoutMs = 12 * 60_000L)
                runProot(
                    listOf("/usr/bin/apt-get", "install", "-y", "python3", "ca-certificates"),
                    timeoutMs = 12 * 60_000L,
                )
            }
            runProot(listOf("/usr/bin/apt-get", "clean"), timeoutMs = 2 * 60_000L)
            File(rootfs, "var/lib/apt/lists").deleteRecursively()
            File(rootfs, "var/lib/apt/lists/partial").mkdirs()
            File(rootfs, "var/cache/apt/archives").deleteRecursively()
            File(rootfs, "var/cache/apt/archives/partial").mkdirs()

            LocalRuntimeState.set(LocalRuntimePhase.INSTALLING, "Starting local Ethos server")
            updateNotification("Starting local Ethos server")
            val command = prootCommand("/opt/ethos") + listOf(
                "/usr/bin/env", "-u", "LD_LIBRARY_PATH",
                "/usr/bin/python3", "main.py",
                "--serve", "--host", "127.0.0.1", "--port", LOCAL_PORT.toString(),
                "--backend", "local", "--profile", "mobile",
            )
            serverProcess = ProcessBuilder(command)
                .directory(File(rootfs, "opt/ethos"))
                .redirectErrorStream(true)
                .apply {
                    environment()["PYTHONUNBUFFERED"] = "1"
                    environment()["LD_LIBRARY_PATH"] = runtimeLibs.absolutePath
                    environment()["PATH"] = UBUNTU_PATH
                    environment()["PROOT_TMP_DIR"] = prootTemp.absolutePath
                    environment()["PROOT_NO_SECCOMP"] = "1"
                    environment()["AGENT_PROVIDER"] = intentProvider
                    environment()["AGENT_MODEL"] = intentModel
                    if (intentProvider == "gemini") environment()["GEMINI_API_KEY"] = intentApiKey
                    if (intentProvider == "openai") environment()["OPENAI_API_KEY"] = intentApiKey
                }
                .start()
            intentApiKey = ""
            val process = serverProcess ?: error("Could not start the local Ethos process")
            var ready = false
            for (attempt in 0 until 40) {
                if (!process.isAlive) error("The local Ethos server exited during startup")
                ready = runCatching {
                    val connection = URL("http://127.0.0.1:$LOCAL_PORT/healthz").openConnection() as HttpURLConnection
                    connection.connectTimeout = 700
                    connection.readTimeout = 700
                    try {
                        connection.responseCode == 200
                    } finally {
                        connection.disconnect()
                    }
                }.getOrDefault(false)
                if (ready) break
                delay(500)
            }
            check(ready) { "Local Ethos did not answer on port $LOCAL_PORT" }
            LocalRuntimeState.set(LocalRuntimePhase.RUNNING, "Local Ethos server is running")
            updateNotification("Local Ethos server is running on port $LOCAL_PORT")
            process.inputStream.bufferedReader().useLines { lines ->
                lines.forEach { line ->
                    if (line.isNotBlank()) updateNotification("Ethos server: ${line.take(120)}")
                }
            }
            if (LocalRuntimeState.value.value.phase != LocalRuntimePhase.STOPPED) {
                fail("The local Ethos server stopped")
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (!stopRequested) fail(error.message ?: "Could not start the local runtime")
        }
    }

    private fun installRuntimeLibraries() {
        val libraryDir = File(applicationInfo.nativeLibraryDir)
        copyIfMissing(File(libraryDir, "libtalloc.so"), File(runtimeLibs, "libtalloc.so.2"))
        copyIfMissing(File(libraryDir, "libandroid-shmem.so"), File(runtimeLibs, "libandroid-shmem.so"))
    }

    private fun installUbuntuBase() {
        LocalRuntimeState.set(LocalRuntimePhase.PREPARING, "Downloading Ubuntu 24.04 for ARM64", 0)
        updateNotification("Downloading Ubuntu 24.04 (first setup)")
        val archive = File(filesDir, "local-runtime/ubuntu-base.tar.gz")
        archive.parentFile?.mkdirs()
        if (!archive.isFile || sha256(archive) != UBUNTU_SHA256) {
            archive.delete()
            val connection = URL(UBUNTU_URL).openConnection() as HttpURLConnection
            connection.connectTimeout = 30_000
            connection.readTimeout = 60_000
            connection.connect()
            check(connection.responseCode in 200..299) { "Ubuntu download failed (${connection.responseCode})" }
            val length = connection.contentLengthLong
            var lastProgress = -1
            connection.inputStream.use { input ->
                FileOutputStream(archive).use { output ->
                    val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                    var copied = 0L
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                        copied += count
                        if (length > 0) {
                            val progress = (copied * 100 / length).toInt()
                            if (progress != lastProgress) {
                                lastProgress = progress
                                LocalRuntimeState.set(LocalRuntimePhase.PREPARING, "Downloading Ubuntu 24.04", progress)
                                updateNotification("Downloading Ubuntu 24.04 · $progress%", progress)
                            }
                        }
                    }
                }
            }
            check(sha256(archive) == UBUNTU_SHA256) { "Ubuntu archive checksum did not match" }
        }

        LocalRuntimeState.set(LocalRuntimePhase.PREPARING, "Unpacking Ubuntu")
        updateNotification("Unpacking Ubuntu runtime")
        rootfs.deleteRecursively()
        rootfs.mkdirs()
        TarArchiveInputStream(GzipCompressorInputStream(BufferedInputStream(FileInputStream(archive)))).use { tar ->
            while (true) {
                val entry = tar.nextEntry ?: break
                val relative = File(entry.name).toPath().normalize()
                check(!relative.isAbsolute && !relative.startsWith("..")) { "Unsafe path in Ubuntu archive" }
                val output = File(rootfs, relative.toString())
                if (!output.canonicalFile.toPath().startsWith(rootfs.canonicalFile.toPath())) {
                    error("Unsafe path in Ubuntu archive")
                }
                when {
                    entry.isDirectory -> output.mkdirs()
                    entry.isSymbolicLink -> {
                        output.parentFile?.mkdirs()
                        runCatching { android.system.Os.symlink(entry.linkName, output.absolutePath) }
                    }
                    entry.isLink -> {
                        val linkTarget = File(rootfs, entry.linkName).canonicalFile
                        check(linkTarget.toPath().startsWith(rootfs.canonicalFile.toPath())) {
                            "Unsafe hard link in Ubuntu archive"
                        }
                        check(linkTarget.isFile) { "Missing hard-link target in Ubuntu archive" }
                        output.parentFile?.mkdirs()
                        Files.copy(linkTarget.toPath(), output.toPath(), StandardCopyOption.REPLACE_EXISTING)
                        output.setExecutable(entry.mode.toInt() and 73 != 0, false)
                    }
                    entry.isFile -> {
                        output.parentFile?.mkdirs()
                        FileOutputStream(output).use { tar.copyTo(it) }
                        output.setExecutable(entry.mode.toInt() and 73 != 0, false)
                    }
                }
            }
        }
        File(rootfs, "etc/resolv.conf").apply {
            delete()
            parentFile?.mkdirs()
            writeText("nameserver 1.1.1.1\nnameserver 8.8.8.8\n")
        }
        archive.delete()
    }

    private fun installServerSource() {
        val destination = File(rootfs, "opt/ethos")
        val marker = File(destination, ".ethos-source-version")
        if (marker.isFile && marker.readText() == SERVER_SOURCE_VERSION) return
        destination.deleteRecursively()
        destination.mkdirs()
        assets.open("ethos-server.zip").use { raw ->
            ZipInputStream(raw.buffered()).use { zip ->
                while (true) {
                    val entry = zip.nextEntry ?: break
                    val output = File(destination, entry.name.removePrefix("ethos/"))
                    check(output.canonicalFile.toPath().startsWith(destination.canonicalFile.toPath())) {
                        "Unsafe path in Ethos server bundle"
                    }
                    if (entry.isDirectory) output.mkdirs() else {
                        output.parentFile?.mkdirs()
                        FileOutputStream(output).use { zip.copyTo(it) }
                    }
                    zip.closeEntry()
                }
            }
        }
        marker.writeText(SERVER_SOURCE_VERSION)
    }

    private suspend fun runProot(command: List<String>, timeoutMs: Long) = withContext(Dispatchers.IO) {
        val output = File(filesDir, "local-runtime/setup.log")
        output.parentFile?.mkdirs()
        val process = ProcessBuilder(prootCommand() + listOf("/usr/bin/env", "-u", "LD_LIBRARY_PATH") + command)
            .directory(rootfs)
            .redirectErrorStream(true)
            .redirectOutput(output)
            .apply {
                environment()["DEBIAN_FRONTEND"] = "noninteractive"
                environment()["LD_LIBRARY_PATH"] = runtimeLibs.absolutePath
                environment()["PATH"] = UBUNTU_PATH
                environment()["PROOT_TMP_DIR"] = prootTemp.absolutePath
                environment()["PROOT_NO_SECCOMP"] = "1"
            }
            .start()
        setupProcess = process
        val finished = process.waitFor(timeoutMs, TimeUnit.MILLISECONDS)
        setupProcess = null
        if (!finished) {
            process.destroyForcibly()
            error("Ubuntu setup timed out")
        }
        val lines = output.useLines { it.filter(String::isNotBlank).toList() }
        val lastLine = lines.lastOrNull()?.takeLast(180).orEmpty()
        val details = lines.takeLast(5).joinToString(" | ") { it.takeLast(220) }.ifBlank { "no error details" }
        if (lastLine.isNotBlank()) {
            LocalRuntimeState.set(LocalRuntimePhase.INSTALLING, lastLine)
            updateNotification(lastLine)
        }
        output.delete()
        if (!stopRequested) {
            check(process.exitValue() == 0) {
                "Ubuntu setup command failed (${command.last()}): $details"
            }
        }
    }

    private fun prootCommand(workingDirectory: String = "/root"): List<String> {
        val proot = File(applicationInfo.nativeLibraryDir, "libproot.so")
        check(proot.canExecute()) { "Bundled PRoot is missing or cannot execute" }
        return listOf(
            proot.absolutePath,
            "-0", "-l", "-r", rootfs.absolutePath,
            "-b", "/dev", "-b", "/proc", "-b", "/sys",
            "-b", "${runtimeLibs.absolutePath}:${runtimeLibs.absolutePath}",
            "-w", workingDirectory,
        )
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun copyIfMissing(source: File, destination: File) {
        if (destination.isFile) return
        check(source.isFile) { "Bundled runtime library is missing: ${source.name}" }
        source.copyTo(destination, overwrite = true)
    }

    private fun fail(message: String) {
        LocalRuntimeState.set(LocalRuntimePhase.FAILED, message)
        updateNotification("Local Ethos failed: ${message.take(100)}")
        serverProcess?.destroy()
        serverProcess = null
        stopSelf()
    }

    private fun stopRuntime() {
        stopRequested = true
        operation?.cancel()
        setupProcess?.destroyForcibly()
        setupProcess = null
        serverProcess?.destroy()
        serverProcess = null
        LocalRuntimeState.set(LocalRuntimePhase.STOPPED, "Local Ethos is stopped")
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun ensureNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, "Local Ethos server", NotificationManager.IMPORTANCE_LOW)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    private fun notification(message: String, progress: Int? = null): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle("Ethos Agent · Local server")
            .setContentText(message)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(
                android.R.drawable.ic_media_pause,
                "Stop server",
                PendingIntent.getService(
                    this,
                    NOTIFICATION_ID,
                    Intent(this, LocalRuntimeService::class.java).setAction(ACTION_STOP),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                ),
            )
            .apply { if (progress != null) setProgress(100, progress, false) }
            .build()

    private fun updateNotification(message: String, progress: Int? = null) {
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification(message, progress))
    }

    override fun onDestroy() {
        operation?.cancel()
        setupProcess?.destroyForcibly()
        setupProcess = null
        serverProcess?.destroy()
        serverProcess = null
        serviceScope.cancel()
        super.onDestroy()
    }

    companion object {
        const val ACTION_START = "ai.ethos.agent.runtime.START"
        const val ACTION_STOP = "ai.ethos.agent.runtime.STOP"
        const val EXTRA_PROVIDER = "provider"
        const val EXTRA_MODEL = "model"
        const val EXTRA_API_KEY = "api_key"
        private const val LOCAL_PORT = 18180
        private const val CHANNEL_ID = "ethos_local_runtime"
        private const val NOTIFICATION_ID = 2408
        private const val SERVER_SOURCE_VERSION = "local-runtime-2026-12"
        private const val UBUNTU_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        private const val UBUNTU_URL = "https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/ubuntu-base-24.04.5-base-arm64.tar.gz"
        private const val UBUNTU_SHA256 = "a91d5a93010193712d346d761372b7c9db6dfcf093893161c64ca107f05914f2"
    }
}
