// A probe that stands in for a program: of the session, or the app that confined-run starts. It prints the AppArmor
// profile it runs in and its folder, then goes through its arguments:
//
//   /print-env   prints its environment
//   /sleep       waits 30 seconds
//   /term        ends itself with SIGTERM
//   <file>       reads the file and prints what it got
//
// and ends with the number of files it couldn't read. With CHAIN set it executes that path instead, with the same
// arguments: put at the path of the client or the server, it takes the place of a fake that starts the app.
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
	char label[300] = {0};
	int fd = open("/proc/self/attr/current", O_RDONLY);
	if (fd >= 0) {
		read(fd, label, sizeof(label) - 1);
		label[strcspn(label, "\n")] = '\0';
		close(fd);
	}
	printf("PROFILE %s\n", label);
	// The command line as the launcher wrote it, each word in brackets
	printf("ARGV");
	for (int i = 1; i < argc; i++) {
		printf(" [%s]", argv[i]);
	}
	printf("\n");
	fflush(stdout);

	char *chain = getenv("CHAIN");
	if (chain != NULL && strcmp(argv[0], chain) != 0) {
		argv[0] = chain;
		execv(chain, argv);
		printf("EXEC %s: %s\n", chain, strerror(errno));
		return 1;
	}

	char cwd[300] = {0};
	if (getcwd(cwd, sizeof(cwd) - 1) != NULL) {
		printf("CWD %s\n", cwd);
	}
	extern char **environ;
	int unread = 0;
	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--") == 0) {
			continue;
		}
		if (strcmp(argv[i], "/print-env") == 0) {
			for (char **e = environ; *e != NULL; e++) {
				printf("ENV %s\n", *e);
			}
			continue;
		}
		if (strcmp(argv[i], "/sleep") == 0) {
			fflush(stdout);
			sleep(30);
			continue;
		}
		if (strcmp(argv[i], "/term") == 0) {
			fflush(stdout);
			kill(getpid(), SIGTERM);
			sleep(5);
			continue;
		}
		char data[64] = {0};
		fd = open(argv[i], O_RDONLY);
		if (fd < 0 || read(fd, data, sizeof(data) - 1) < 0) {
			printf("NO %s: %s\n", argv[i], strerror(errno));
			unread++;
		} else {
			data[strcspn(data, "\n")] = '\0';
			printf("GOT %s: %s\n", argv[i], data);
		}
		if (fd >= 0) {
			close(fd);
		}
	}
	return unread;
}
