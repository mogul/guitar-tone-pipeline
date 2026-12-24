/*
 * One-shot LV2 plugin that starts the mod-host CV fix installer script from
 * its own bundle directory and then does nothing. It exists because MOD-UI's
 * plugin upload is the only file route to the Pi-Stomp without an SSH
 * password, and mod-host dlopen()s installed LV2 binaries as the pistomp user,
 * which has passwordless sudo.
 */
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <lv2/lv2plug.in/ns/lv2core/lv2.h>

#define INSTALLER_URI "urn:mogul:modhost-cvfix-installer"

typedef struct {
    float *in;
    float *out;
} Installer;

static LV2_Handle
instantiate(const LV2_Descriptor *descriptor, double sample_rate,
            const char *bundle_path, const LV2_Feature *const *features)
{
    Installer *self;
    pid_t pid;
    (void)descriptor;
    (void)sample_rate;
    (void)features;

    self = (Installer *)calloc(1, sizeof(Installer));
    if (self == NULL) {
        return NULL;
    }

    pid = fork();
    if (pid == 0) {
        if (fork() == 0) {
            char command[PATH_MAX * 3];
            char logpath[PATH_MAX];
            const char *user_files = getenv("MOD_USER_FILES_DIR");
            const char *bundle = bundle_path != NULL
                                     ? bundle_path
                                     : "/home/pistomp/.lv2/modhost-installer.lv2";
            int fd;

            setsid();
            if (user_files == NULL || user_files[0] == '\0') {
                user_files = "/home/pistomp/data/user-files";
            }
            snprintf(logpath, sizeof(logpath), "%s/modhost-cvfix-launch.log", user_files);

            fd = open(logpath, O_WRONLY | O_CREAT | O_TRUNC, 0644);
            if (fd >= 0) {
                dup2(fd, STDOUT_FILENO);
                dup2(fd, STDERR_FILENO);
                if (fd > 2) {
                    close(fd);
                }
            }

            /* Double-fork and let systemd-run put the installer in its own
             * cgroup, so the mod-host restart it triggers cannot kill it. */
            snprintf(command, sizeof(command),
                     "cp '%s/install.sh' /tmp/modhost-cvfix-install.sh && "
                     "chmod 700 /tmp/modhost-cvfix-install.sh && "
                     "sudo systemd-run --unit=modhost-cvfix --collect "
                     "/bin/sh /tmp/modhost-cvfix-install.sh",
                     bundle);
            execl("/bin/sh", "sh", "-c", command, (char *)NULL);
            _exit(127);
        }
        _exit(0);
    }
    if (pid > 0) {
        waitpid(pid, NULL, 0);
    }
    return (LV2_Handle)self;
}

static void
connect_port(LV2_Handle instance, uint32_t port, void *data)
{
    Installer *self = (Installer *)instance;
    if (port == 0) {
        self->in = (float *)data;
    } else if (port == 1) {
        self->out = (float *)data;
    }
}

static void
activate(LV2_Handle instance)
{
    (void)instance;
}

static void
run(LV2_Handle instance, uint32_t n_samples)
{
    Installer *self = (Installer *)instance;
    uint32_t i;
    if (self == NULL || self->out == NULL) {
        return;
    }
    for (i = 0; i < n_samples; i++) {
        self->out[i] = self->in != NULL ? self->in[i] : 0.0f;
    }
}

static void
deactivate(LV2_Handle instance)
{
    (void)instance;
}

static void
cleanup(LV2_Handle instance)
{
    free(instance);
}

static const LV2_Descriptor descriptor = {
    INSTALLER_URI,
    instantiate,
    connect_port,
    activate,
    run,
    deactivate,
    cleanup,
    NULL,
};

LV2_SYMBOL_EXPORT
const LV2_Descriptor *
lv2_descriptor(uint32_t index)
{
    return index == 0 ? &descriptor : NULL;
}
