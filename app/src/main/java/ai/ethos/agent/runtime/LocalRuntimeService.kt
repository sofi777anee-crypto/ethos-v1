package ai.ethos.agent.runtime

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.ContentValues
import android.content.Intent
import android.app.PendingIntent
import android.os.Build
import android.os.Environment
import android.os.IBinder
import android.provider.MediaStore
import android.system.Os
import android.system.OsConstants
import android.util.Log
import androidx.core.app.NotificationCompat
import ai.ethos.agent.BuildConfig
import ai.ethos.agent.R
import ai.ethos.agent.data.LocalApiKeyStore
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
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
    private lateinit var dataRoot: File
    private lateinit var runtimeLibs: File
    private lateinit var prootTemp: File
    private lateinit var prootLoader: File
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
                intentApiKey = intent?.getStringExtra(EXTRA_API_KEY).orEmpty().ifBlank {
                    LocalApiKeyStore(applicationContext).read(intentProvider)
                }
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
            dataRoot = File(filesDir, "local-runtime/ethos-data").apply { mkdirs() }
            runtimeLibs = File(filesDir, "local-runtime/libs").apply { mkdirs() }
            prootTemp = File(filesDir, "local-runtime/proot-tmp").apply { mkdirs() }
            prootLoader = File(applicationInfo.nativeLibraryDir, "libloader.so")
            File(filesDir, "local-runtime/setup-trace.log").writeText("")
            trace("prepareAndStart version=${BuildConfig.VERSION_NAME} sdk=${Build.VERSION.SDK_INT}")
            val migratedFiles = RuntimeDataMigration.migrate(File(rootfs, "opt/ethos"), dataRoot)
            if (migratedFiles > 0) {
                trace("migrated $migratedFiles legacy data files to ${dataRoot.absolutePath}")
            }
            installRuntimeLibraries()
            if (!isUbuntuRuntimeReady()) {
                trace("Ubuntu runtime layout missing or outdated; extracting fresh copy")
                installUbuntuBase()
            } else {
                trace("Ubuntu runtime layout verified")
            }
            ensureRuntimeDirectories()
            installServerSource()

            val pythonReady = File(rootfs, "usr/bin/python3").exists()
            val certificatesReady = File(rootfs, "etc/ssl/certs/ca-certificates.crt").isFile
            val hasPackageIndex = File(rootfs, "var/lib/apt/lists").listFiles()?.isNotEmpty() == true
            if (!pythonReady || !certificatesReady) {
                LocalRuntimeState.set(LocalRuntimePhase.INSTALLING, "Installing Python in Ubuntu")
                updateNotification("Installing Python in Ubuntu")
                if (!pythonReady || !hasPackageIndex) {
                    runProot(listOf("/usr/bin/apt-get", "update"), timeoutMs = 12 * 60_000L)
                }
                runProot(listOf("/usr/bin/dpkg", "--configure", "-a"), timeoutMs = 12 * 60_000L, allowFailure = true)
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
                "--data-root", GUEST_DATA_ROOT,
            )
            serverProcess = ProcessBuilder(command)
                .directory(File(rootfs, "opt/ethos"))
                .redirectErrorStream(true)
                .apply {
                    environment().applyGuestEnvironment()
                    environment()["PYTHONUNBUFFERED"] = "1"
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
            trace("local Ethos server answered on port $LOCAL_PORT")
            publishDiagnostics("running")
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
        trace("unpacking Ubuntu base archive")
        rootfs.deleteRecursively()
        rootfs.mkdirs()
        var dirs = 0
        var files = 0
        var symlinks = 0
        var hardlinks = 0
        val symlinkFailures = mutableListOf<String>()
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
                    entry.isDirectory -> {
                        output.mkdirs()
                        dirs++
                    }
                    entry.isSymbolicLink -> {
                        if (!RuntimeArchivePolicy.symlinkTargetWithinRoot(entry.name, entry.linkName)) {
                            error("Unsafe symlink in Ubuntu archive: ${entry.name}")
                        }
                        output.parentFile?.mkdirs()
                        try {
                            android.system.Os.symlink(entry.linkName, output.absolutePath)
                            symlinks++
                        } catch (error: Throwable) {
                            symlinkFailures += "${entry.name} -> ${entry.linkName}: ${error.message}"
                        }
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
                        hardlinks++
                    }
                    entry.isFile -> {
                        output.parentFile?.mkdirs()
                        FileOutputStream(output).use { tar.copyTo(it) }
                        output.setExecutable(entry.mode.toInt() and 73 != 0, false)
                        files++
                    }
                }
            }
        }
        trace("extracted dirs=$dirs files=$files symlinks=$symlinks hardlinks=$hardlinks symlinkFailures=${symlinkFailures.size}")
        check(symlinkFailures.isEmpty()) {
            "Ubuntu extraction could not create symlinks (${symlinkFailures.size}): " +
                symlinkFailures.take(3).joinToString(" | ")
        }
        File(rootfs, "etc/resolv.conf").apply {
            delete()
            parentFile?.mkdirs()
            writeText("nameserver 1.1.1.1\nnameserver 8.8.8.8\n")
        }
        check(File(rootfs, "lib/ld-linux-aarch64.so.1").isFile) { "Ubuntu runtime is missing the dynamic loader" }
        check(File(rootfs, "usr/bin/env").isFile) { "Ubuntu runtime is missing /usr/bin/env" }
        File(rootfs, RUNTIME_MARKER).writeText(RUNTIME_LAYOUT_VERSION)
        trace("Ubuntu runtime validated and marked $RUNTIME_LAYOUT_VERSION")
        archive.delete()
    }

    private fun isUbuntuRuntimeReady(): Boolean {
        val marker = File(rootfs, RUNTIME_MARKER)
        if (!marker.isFile || marker.readText().trim() != RUNTIME_LAYOUT_VERSION) return false
        return listOf(
            "usr/bin/env",
            "usr/bin/apt-get",
            "lib/ld-linux-aarch64.so.1",
            "usr/lib/ld-linux-aarch64.so.1",
            "usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1",
            "bin/sh",
        ).all { File(rootfs, it).exists() }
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

    private suspend fun runProot(command: List<String>, timeoutMs: Long, allowFailure: Boolean = false) = withContext(Dispatchers.IO) {
        val output = File(filesDir, "local-runtime/setup.log")
        output.parentFile?.mkdirs()
        val process = ProcessBuilder(prootCommand() + listOf("/usr/bin/env", "-u", "LD_LIBRARY_PATH") + command)
            .directory(rootfs)
            .redirectErrorStream(true)
            .redirectOutput(output)
            .apply {
                environment().applyGuestEnvironment()
                environment()["DEBIAN_FRONTEND"] = "noninteractive"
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
        val firstDetails = lines.take(3).joinToString(" | ") { it.take(200) }
        val tail = if (lines.size > 3) lines.last().take(200) else ""
        val details = listOf(firstDetails, tail).filter { it.isNotBlank() }.joinToString(" | ").ifBlank { "no error details" }
        if (lastLine.isNotBlank()) {
            LocalRuntimeState.set(LocalRuntimePhase.INSTALLING, lastLine)
            updateNotification(lastLine)
        }
        output.delete()
        val exitCode = process.exitValue()
        if (exitCode != 0) {
            trace(
                "proot failed exit=$exitCode: ${command.joinToString(" ")}\n" +
                    lines.takeLast(80).joinToString("\n"),
            )
        } else {
            trace("proot ok: ${command.joinToString(" ")} (${lines.size} lines, last: ${lastLine.take(140)})")
        }
        if (!stopRequested && !allowFailure) {
            check(exitCode == 0) {
                "Ubuntu setup command failed (${command.last()}): $details"
            }
        }
    }

    private fun MutableMap<String, String>.applyGuestEnvironment() {
        clear()
        put("PATH", UBUNTU_PATH)
        put("HOME", "/root")
        put("TMPDIR", "/tmp")
        put("TEMP", "/tmp")
        put("TMP", "/tmp")
        put("LANG", "C.UTF-8")
        put("LC_ALL", "C.UTF-8")
        put("TERM", "dumb")
        put("LD_LIBRARY_PATH", runtimeLibs.absolutePath)
        put("PROOT_LOADER", prootLoader.absolutePath)
        put("PROOT_TMP_DIR", prootTemp.absolutePath)
        put("PROOT_NO_SECCOMP", "1")
    }

    private fun ensureRuntimeDirectories() {
        listOf("tmp", "var/tmp").forEach { relative ->
            val directory = File(rootfs, relative)
            directory.mkdirs()
            runCatching { Os.chmod(directory.absolutePath, 0x3FF) }
        }
        File(rootfs, "root").mkdirs()
        // PRoot bind mounts need the guest-side mount point to exist so the
        // durable data root can be mounted at /opt/ethos-data.
        File(rootfs, "opt/ethos-data").mkdirs()
    }

    private fun prootCommand(workingDirectory: String = "/root"): List<String> {
        val proot = File(applicationInfo.nativeLibraryDir, "libproot.so")
        check(proot.canExecute()) { "Bundled PRoot is missing or cannot execute" }
        check(prootLoader.isFile && prootLoader.canExecute()) { "Bundled PRoot loader is missing or cannot execute" }
        return listOf(
            proot.absolutePath,
            "-0", "-l", "-r", rootfs.absolutePath,
            "-b", "/dev", "-b", "/proc", "-b", "/sys",
            "-b", "${runtimeLibs.absolutePath}:${runtimeLibs.absolutePath}",
            "-b", "${dataRoot.absolutePath}:$GUEST_DATA_ROOT",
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
        trace("FAILED: $message")
        publishDiagnostics("failed")
        updateNotification("Local Ethos failed: ${message.take(100)}")
        serverProcess?.destroy()
        serverProcess = null
        stopSelf()
    }

    private fun trace(message: String) {
        Log.i(TAG, message)
        runCatching {
            val traceFile = File(filesDir, "local-runtime/setup-trace.log")
            traceFile.parentFile?.mkdirs()
            val time = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
            traceFile.appendText("[$time] $message\n")
        }
    }

    private fun publishDiagnostics(status: String) {
        runCatching {
            val traceFile = File(filesDir, "local-runtime/setup-trace.log")
            val traceText = if (traceFile.isFile) traceFile.readText().takeLast(48_000) else "(no trace)"
            val rootChecks = if (::rootfs.isInitialized) {
                listOf(
                    "usr/bin/env",
                    "usr/bin/apt-get",
                    "usr/bin/python3",
                    "lib/ld-linux-aarch64.so.1",
                    "usr/lib/ld-linux-aarch64.so.1",
                    "usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1",
                    "bin/sh",
                    RUNTIME_MARKER,
                ).joinToString("\n") { path ->
                    val file = File(rootfs, path)
                    val isSymlink = runCatching { Files.isSymbolicLink(file.toPath()) }.getOrDefault(false)
                    "  $path: exists=${file.exists()} isFile=${file.isFile} isSymlink=$isSymlink"
                }
            } else {
                "  (rootfs not initialized)"
            }
            val text = buildString {
                appendLine("Ethos Agent ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE}) local runtime diagnostics")
                appendLine("time=${Date()}")
                appendLine("status=$status")
                appendLine("sdk=${Build.VERSION.SDK_INT} release=${Build.VERSION.RELEASE}")
                appendLine("filesDir=$filesDir")
                appendLine("cacheDir=$cacheDir")
                appendLine("nativeLibraryDir=${applicationInfo.nativeLibraryDir}")
                if (::dataRoot.isInitialized) {
                    val dataFiles = dataRoot.walkTopDown().filter { it.isFile }.take(80).map { it.relativeTo(dataRoot).path }.toList()
                    appendLine("dataRoot=${dataRoot.absolutePath} exists=${dataRoot.isDirectory} files=${dataFiles.size}")
                    dataFiles.take(20).forEach { appendLine("  data/$it") }
                } else {
                    appendLine("dataRoot=(not initialized)")
                }
                appendLine("rootfs checks:")
                appendLine(rootChecks)
                appendLine("runtime environment:")
                appendLine(runtimeEnvironmentReport())
                appendLine("trace:")
                appendLine(traceText)
            }
            val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
            writeDownloadFile("ethos-setup-$stamp.txt", text)
        }
    }

    private fun writeDownloadFile(name: String, text: String) {
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "text/plain")
            put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/")
        }
        val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return
        contentResolver.openOutputStream(uri)?.use { it.write(text.toByteArray()) }
    }

    private fun runtimeEnvironmentReport(): String = buildString {
        val selinux = runCatching {
            File("/proc/self/attr/current").readText().trim { it <= ' ' }
        }.getOrDefault("unknown")
        val status = runCatching {
            File("/proc/self/status").readLines()
                .filter { it.startsWith("Uid:") || it.startsWith("Gid:") || it.startsWith("NoNewPrivs:") || it.startsWith("Seccomp:") }
                .joinToString("; ")
        }.getOrDefault("unknown")
        appendLine("  targetSdk=${applicationInfo.targetSdkVersion} minSdk=${applicationInfo.minSdkVersion} uid=${android.os.Process.myUid()}")
        appendLine("  selinux=$selinux")
        appendLine("  proc=$status")
        if (::rootfs.isInitialized) {
            appendLine("  env=${fileDescription(File(rootfs, "usr/bin/env"))}")
            appendLine("  loader=${fileDescription(File(rootfs, "lib/ld-linux-aarch64.so.1"))}")
            appendLine("  realLoader=${fileDescription(File(rootfs, "usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1"))}")
        }
        if (::prootLoader.isInitialized) {
            appendLine("  prootLoader=${prootLoader.absolutePath} ${fileDescription(prootLoader)}")
        }
        if (::prootTemp.isInitialized) {
            appendLine("  prootTemp=${prootTemp.absolutePath} dirMode=${fileDescription(prootTemp)}")
            val files = prootTemp.listFiles()?.sortedByDescending { it.lastModified() }?.take(6).orEmpty()
            appendLine("  prootTempFiles=${files.size}")
            files.forEach { appendLine("    ${it.name} len=${it.length()} ${fileDescription(it)}") }
        }
        appendLine("  execProbeFiles=${execProbe(File(filesDir, "local-runtime/exec-probe"))}")
        appendLine("  execProbeCache=${execProbe(File(cacheDir, "exec-probe"))}")
    }

    private fun fileDescription(file: File): String {
        val stat = runCatching { Os.stat(file.absolutePath) }.getOrNull() ?: return "missing"
        val xOk = runCatching { Os.access(file.absolutePath, OsConstants.X_OK) }.getOrDefault(false)
        val mode = Integer.toOctalString(stat.st_mode and 0x1FF)
        return "mode=$mode uid=${stat.st_uid} x_ok=$xOk"
    }

    private fun execProbe(directory: File): String {
        val target = File(directory.apply { mkdirs() }, "exec-probe")
        return runCatching {
            File("/system/bin/sh").copyTo(target, overwrite = true)
            target.setExecutable(true, true)
            val probe = ProcessBuilder(target.absolutePath, "-c", "echo probe-ok")
                .redirectErrorStream(true)
                .start()
            val finished = probe.waitFor(5, TimeUnit.SECONDS)
            if (!finished) {
                probe.destroyForcibly()
                "timeout"
            } else {
                val output = probe.inputStream.bufferedReader().use { it.readText() }.trim().take(160)
                val details = fileDescription(target)
                target.delete()
                "exit=${probe.exitValue()} out=$output $details"
            }
        }.getOrElse { error -> "error=${error.javaClass.simpleName}: ${error.message}" }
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
        private const val TAG = "EthosLocal"
        private const val RUNTIME_MARKER = ".ethos-runtime-layout"
        private const val RUNTIME_LAYOUT_VERSION = "3"
        private const val GUEST_DATA_ROOT = "/opt/ethos-data"
        private const val CHANNEL_ID = "ethos_local_runtime"
        private const val NOTIFICATION_ID = 2408
        private const val SERVER_SOURCE_VERSION = "local-runtime-data-root-2026-12-24"
        private const val UBUNTU_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        private const val UBUNTU_URL = "https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/ubuntu-base-24.04.5-base-arm64.tar.gz"
        private const val UBUNTU_SHA256 = "a91d5a93010193712d346d761372b7c9db6dfcf093893161c64ca107f05914f2"
    }
}
