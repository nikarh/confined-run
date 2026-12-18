VERSION := $(shell cat VERSION)

PREFIX ?= /usr
BINDIR ?= $(PREFIX)/bin
LIBDIR ?= $(PREFIX)/lib/confined-run
MANDIR ?= $(PREFIX)/share/man
DOCDIR ?= $(PREFIX)/share/doc/confined-run
LICENSEDIR ?= $(PREFIX)/share/licenses/confined-run

SCDOC ?= scdoc
PYTHON ?= python3
RUFF ?= ruff
APPARMOR_PARSER ?= apparmor_parser
INSTALL ?= install

# The sources name the default paths; a build for another PREFIX gets its own
SUBST = sed -e 's|@VERSION@|$(VERSION)|g' \
	-e 's|/usr/lib/confined-run|$(LIBDIR)|g' \
	-e 's|/usr/bin/confined-run|$(BINDIR)/confined-run|g'

SCRIPTS := build/confined-run build/server build/xdg-open
MANPAGES := build/confined-run.1 build/confined-run.toml.5
EXAMPLES := $(patsubst %,build/%,$(shell find examples -type f))

all: $(SCRIPTS) $(MANPAGES) $(EXAMPLES)

build/%: src/% VERSION
	@mkdir -p $(@D)
	$(SUBST) $< > $@
	chmod 755 $@

build/%: man/%.scd VERSION
	@command -v $(SCDOC) > /dev/null || { echo "scdoc is needed for the man pages: install it, or set SCDOC" >&2; exit 1; }
	@mkdir -p $(@D)
	$(SUBST) $< | $(SCDOC) > $@

build/examples/%: examples/% VERSION
	@mkdir -p $(@D)
	$(SUBST) $< > $@

check:
	$(PYTHON) -I -B -m unittest discover -s tests -t . -v

lint:
	$(RUFF) check --no-cache src/confined-run src/server src/xdg-open tests

# Parses the example AppArmor profiles, without loading them
check-profiles: $(EXAMPLES)
	cd build/examples/apparmor.d && $(APPARMOR_PARSER) -Q -K -I . \
		confined-run greetd user-session confined-run.firefox

install: all
	$(INSTALL) -Dm755 build/confined-run $(DESTDIR)$(BINDIR)/confined-run
	$(INSTALL) -Dm755 build/server $(DESTDIR)$(LIBDIR)/server
	$(INSTALL) -Dm755 build/xdg-open $(DESTDIR)$(LIBDIR)/bin/xdg-open
	$(INSTALL) -Dm644 build/confined-run.1 $(DESTDIR)$(MANDIR)/man1/confined-run.1
	$(INSTALL) -Dm644 build/confined-run.toml.5 $(DESTDIR)$(MANDIR)/man5/confined-run.toml.5
	$(INSTALL) -Dm644 -t $(DESTDIR)$(LICENSEDIR) LICENSE-MIT LICENSE-APACHE
	cd build/examples && find . -type f -exec $(INSTALL) -Dm644 {} $(DESTDIR)$(DOCDIR)/examples/{} \;

uninstall:
	rm -f $(DESTDIR)$(BINDIR)/confined-run $(DESTDIR)$(LIBDIR)/server $(DESTDIR)$(LIBDIR)/bin/xdg-open
	rm -f $(DESTDIR)$(MANDIR)/man1/confined-run.1 $(DESTDIR)$(MANDIR)/man5/confined-run.toml.5
	rm -rf $(DESTDIR)$(LICENSEDIR) $(DESTDIR)$(DOCDIR)
	-rmdir $(DESTDIR)$(LIBDIR)/bin $(DESTDIR)$(LIBDIR)

clean:
	rm -rf build

.PHONY: all check lint check-profiles install uninstall clean
