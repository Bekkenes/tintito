# TinTito for Linux.
#
#   make run                      run from the source tree
#   make check                    unit tests
#   sudo make install             install to /usr/local
#   make install PREFIX=~/.local  install for your user only
#
# Needs Python 3.11+, PyGObject, GTK 4, WebKitGTK 6.0 and libsoup 3.

PREFIX ?= /usr/local
DESTDIR ?=
PYTHON ?= python3
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share
APPDIR ?= $(DATADIR)/tintito
APP_ID = io.github.bekkenes.tintito
WEB = ../public

PY_FILES = $(wildcard tintito/*.py)
ICONS = $(shell cd icons && find hicolor -name '*.png')

.PHONY: all run check smoke install uninstall

all:
	@echo "Nothing to build. Try: make run, make check, make install"

run:
	$(PYTHON) -m tintito

check:
	$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

# Needs a display, a session bus and the demo MUD (bun tools/demo-mud.js).
smoke:
	$(PYTHON) tests/smoke.py

install:
	install -d "$(DESTDIR)$(BINDIR)" "$(DESTDIR)$(APPDIR)/tintito" "$(DESTDIR)$(APPDIR)/web"
	sed -e 's|@APPDIR@|$(APPDIR)|g' -e 's|@DATADIR@|$(DATADIR)|g' -e 's|@BINDIR@|$(BINDIR)|g' \
	    -e 's|@PYTHON@|$(PYTHON)|g' bin/tintito.in > "$(DESTDIR)$(BINDIR)/tintito"
	chmod 755 "$(DESTDIR)$(BINDIR)/tintito"
	install -m 644 $(PY_FILES) "$(DESTDIR)$(APPDIR)/tintito/"
	cd $(WEB) && find . -type f \
	    -exec install -D -m 644 {} "$(DESTDIR)$(APPDIR)/web/{}" \;
	for icon in $(ICONS); do \
	    install -D -m 644 "icons/$$icon" "$(DESTDIR)$(DATADIR)/icons/$$icon"; \
	done
	install -D -m 644 data/$(APP_ID).desktop "$(DESTDIR)$(DATADIR)/applications/$(APP_ID).desktop"
	install -D -m 644 data/$(APP_ID).metainfo.xml "$(DESTDIR)$(DATADIR)/metainfo/$(APP_ID).metainfo.xml"
	install -D -m 644 ../LICENSE "$(DESTDIR)$(DATADIR)/licenses/tintito/LICENSE"

uninstall:
	rm -f "$(DESTDIR)$(BINDIR)/tintito"
	rm -rf "$(DESTDIR)$(APPDIR)"
	for icon in $(ICONS); do rm -f "$(DESTDIR)$(DATADIR)/icons/$$icon"; done
	rm -f "$(DESTDIR)$(DATADIR)/applications/$(APP_ID).desktop"
	rm -f "$(DESTDIR)$(DATADIR)/metainfo/$(APP_ID).metainfo.xml"
	rm -rf "$(DESTDIR)$(DATADIR)/licenses/tintito"
