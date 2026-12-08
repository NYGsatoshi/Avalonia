import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ClipboardVerificationFocus extends Extension {
    enable() {
        this._dir = GLib.getenv('MUTTER_TEST_FOCUS_DIR');
        if (!this._dir)
            throw new Error('This extension requires the isolated CI focus directory');
        this._last = '';
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
            try {
                this._tick();
            } catch (error) {
                console.error('AVALONIA_FOCUS_ERROR: ' + error);
            }
            return GLib.SOURCE_CONTINUE;
        });
        GLib.file_set_contents(this._dir + '/ready', 'ready\n');
    }

    _tick() {
        const path = this._dir + '/request';
        if (!GLib.file_test(path, GLib.FileTest.EXISTS))
            return;
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            return;
        const request = new TextDecoder().decode(bytes).trim();
        const prefix = request === 'firefox' ? 'Clipboard 22887' :
            (request === 'before' || request === 'after') ? 'Wayland Clipboard Probe' : null;
        if (prefix === null)
            return;
        const window = global.get_window_actors().map(actor => actor.meta_window)
            .find(candidate => (candidate.get_title() ?? '').startsWith(prefix));
        if (!window)
            return;
        if (Main.overview.visible)
            Main.overview.hide();
        if (global.display.focus_window !== window)
            Main.activateWindow(window);
        const state = JSON.stringify({
            request,
            title: window.get_title(),
            focusedTitle: global.display.focus_window?.get_title() ?? null,
            focused: global.display.focus_window === window,
            overview: Main.overview.visible,
            normal: Main.actionMode === Shell.ActionMode.NORMAL,
        });
        if (state !== this._last) {
            this._last = state;
            GLib.file_set_contents(this._dir + '/status.json', state);
            console.log('AVALONIA_FOCUS: ' + state);
        }
    }

    disable() {
        if (this._timer) {
            GLib.Source.remove(this._timer);
            this._timer = 0;
        }
    }
}
