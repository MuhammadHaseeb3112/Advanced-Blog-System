/*
 * Live WebSocket with automatic reconnect.
 *
 *   const socket = openLiveSocket('/ws/blog/12/');
 *   socket.onmessage = (event) => { ... };   // same handlers as a WebSocket
 *
 * Reconnects with exponential backoff (1 s, 2 s, 4 s ... up to 30 s, with
 * jitter) after a dropped connection, a server restart or a deploy; right
 * away when the browser comes back online or the tab becomes visible again.
 * Stops for good when the server refuses the connection with an
 * application close code (4000-4999, e.g. 4401 = not signed in) or when
 * close() is called. `onreconnect` runs after every successful reconnect.
 */
(function () {
    'use strict';

    var MIN_DELAY = 1000;
    var MAX_DELAY = 30000;

    function LiveSocket(path) {
        this.url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + path;
        this.attempt = 0;
        this.opened = false;
        this.stopped = false;
        this.timer = null;
        this.ws = null;
        this.onopen = null;
        this.onmessage = null;
        this.onerror = null;
        this.onclose = null;
        this.onreconnect = null;

        var self = this;
        this._wake = function () { self._reconnectNow(); };
        window.addEventListener('online', this._wake);
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'visible') { self._wake(); }
        });
        window.addEventListener('pagehide', function () { self.close(); });

        this._connect();
    }

    LiveSocket.prototype._connect = function () {
        var self = this;
        if (this.stopped) { return; }
        var ws = new WebSocket(this.url);
        this.ws = ws;

        ws.onopen = function (event) {
            var wasOpenBefore = self.opened;
            self.opened = true;
            self.attempt = 0;
            if (self.onopen) { self.onopen(event); }
            if (wasOpenBefore && self.onreconnect) { self.onreconnect(event); }
        };
        ws.onmessage = function (event) {
            if (self.onmessage) { self.onmessage(event); }
        };
        ws.onerror = function (event) {
            if (self.onerror) { self.onerror(event); }
        };
        ws.onclose = function (event) {
            if (self.onclose) { self.onclose(event); }
            if (self.ws !== ws) { return; }
            if (event.code >= 4000 && event.code < 5000) {
                self.stopped = true;   // refused by the app: do not retry
                return;
            }
            self._schedule();
        };
    };

    LiveSocket.prototype._schedule = function () {
        if (this.stopped || this.timer) { return; }
        var delay = Math.min(MAX_DELAY, MIN_DELAY * Math.pow(2, this.attempt));
        delay = delay / 2 + Math.random() * delay / 2;   // jitter
        this.attempt += 1;
        var self = this;
        this.timer = setTimeout(function () {
            self.timer = null;
            self._connect();
        }, delay);
    };

    LiveSocket.prototype._reconnectNow = function () {
        if (this.stopped || !this.ws) { return; }
        if (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING) { return; }
        clearTimeout(this.timer);
        this.timer = null;
        this._connect();
    };

    LiveSocket.prototype.send = function (data) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) { this.ws.send(data); return true; }
        return false;
    };

    LiveSocket.prototype.close = function () {
        this.stopped = true;
        clearTimeout(this.timer);
        if (this.ws) { this.ws.close(1000); }
    };

    window.openLiveSocket = function (path) { return new LiveSocket(path); };
})();
