// Stands in for the real app at its path, where a check needs a program that reads nothing: if a check ends up running
// this instead of the probe, no private file is read.
#include <stdio.h>

int main(void) {
	puts("REAL PROGRAM");
	return 0;
}
