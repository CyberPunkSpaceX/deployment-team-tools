package ca.cyberpunkx.mbs.data

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/**
 * Uploads the outbox in the background, even with the app closed: Android runs it as soon as the
 * phone has a network again (and retries with back-off while the server is unreachable).
 */
class SyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val engine = SyncEngine(applicationContext)
        if (!Settings.load(applicationContext).configured || engine.pendingCount() == 0) return Result.success()
        val r = engine.run()
        return when {
            r.offline && runAttemptCount < 50 -> Result.retry()
            else -> Result.success()     // parked items wait for a human; nothing to retry
        }
    }

    companion object {
        private const val NOW = "dtt-sync"
        private const val PERIODIC = "dtt-sync-periodic"

        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        /** Something was queued: upload it now, or the moment there's signal. */
        fun kick(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(online)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(ctx).enqueueUniqueWork(NOW, ExistingWorkPolicy.APPEND_OR_REPLACE, req)
        }

        /** Safety net: every 15 min (Android's minimum) while there's a network, in case a kick got lost. */
        fun schedulePeriodic(ctx: Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES).setConstraints(online).build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun cancelAll(ctx: Context) {
            WorkManager.getInstance(ctx).cancelUniqueWork(NOW)
            WorkManager.getInstance(ctx).cancelUniqueWork(PERIODIC)
        }
    }
}
