package app.stayhard;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Cada cuarto de hora: si el móvil ha cerrado la vigilancia, la vuelve a abrir. */
public final class ReviveJob extends JobService {
    static void schedule(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        if (jobs.getPendingJob(1) != null) return;
        jobs.schedule(new JobInfo.Builder(1, new ComponentName(context, ReviveJob.class)).setPeriodic(15 * 60_000).setPersisted(true).build());
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        WatchService.start(this);
        return false;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return false;
    }
}
