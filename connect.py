"""How Nucle's AI reaches engineering software: the Model Context Protocol (MCP), revision 2026-07-28, over HTTP.

serve() opens software to an AI. Connection is the other side: it finds out what a server offers and uses it.
Nucle's own programs are one such server, open only inside this machine. More software is added in connections.json."""
import base64
import hmac
import http.client
import json
import re
import select
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

VERSION, LEGACY = "2026-07-28", "2025-11-25"
META = "io.modelcontextprotocol/"
HEADER_WRONG, VERSION_WRONG = -32020, -32022


def header(value):
    """A value as it may stand in an HTTP header."""
    value = str(value).lower() if isinstance(value, bool) else str(value)
    if re.fullmatch(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?", value) and not (value.startswith("=?base64?") and value.endswith("?=")):
        return value
    return f"=?base64?{base64.b64encode(value.encode()).decode()}?="


def unheader(value):
    if value and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode()
        except ValueError:
            return None
    return value


# ---------- Opening software to an AI ----------

def serve(name, version, key, tools, instructions, port=0):
    """Offer tools on 127.0.0.1 and return the port. tools: {name: (description, schema, output schema, work)}, where work(arguments, gone) returns
    (what the AI reads, the full result, whether it worked). Only somebody with the key can use them."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version, timeout = "HTTP/1.1", 60

        def log_message(self, *_):
            pass

        def send(self, status, body=None):
            data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            if status == 405:
                self.send_header("Allow", "POST")
            if status == 401:
                self.send_header("WWW-Authenticate", "Bearer")
            self.end_headers()
            self.wfile.write(data)

        def refuse(self, status, code, message, id_=None, **data):
            self.send(status, {"jsonrpc": "2.0", **({"id": id_} if id_ is not None else {}), "error": {"code": code, "message": message, **({"data": data} if data else {})}})

        def do_GET(self):
            self.close_connection = True
            self.refuse(405, -32600, "Only POST is used here")
        do_DELETE = do_GET

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if self.headers.get("Origin") or self.path != "/mcp" or not hmac.compare_digest((self.headers.get("Authorization") or "").encode(), f"Bearer {key}".encode()) or not 0 < size <= 2_000_000:
                self.close_connection = True  # A web page never has business here.
                return self.refuse(403 if self.headers.get("Origin") else 404 if self.path != "/mcp" else 413 if size > 2_000_000 else 401, -32600, "Not allowed")
            try:
                asked = json.loads(self.rfile.read(size))
                method, params = asked["method"], asked.get("params") or {}
                meta = params.get("_meta") or {}
                assert asked["jsonrpc"] == "2.0" and isinstance(method, str) and isinstance(meta, dict)
            except (ValueError, KeyError, TypeError, AttributeError, AssertionError):
                return self.refuse(400, -32600, "Not a JSON-RPC request")
            if "id" not in asked:
                return self.send(202)
            id_, said, wanted = asked["id"], self.headers.get("MCP-Protocol-Version"), meta.get(META + "protocolVersion")
            if said != wanted or not said:
                return self.refuse(400, HEADER_WRONG, "MCP-Protocol-Version must be given, and be the same in the header and the request", id_)
            if said != VERSION:
                return self.refuse(400, VERSION_WRONG, "Unsupported protocol version", id_, supported=[VERSION], requested=said)
            if self.headers.get("Mcp-Method") != method or (method == "tools/call" and unheader(self.headers.get("Mcp-Name")) != params.get("name")):
                return self.refuse(400, HEADER_WRONG, "The headers do not match the request", id_)
            if META + "clientCapabilities" not in meta:
                return self.refuse(400, -32602, "The client's capabilities are missing", id_)
            result = lambda **more: {"jsonrpc": "2.0", "id": id_, "result": {"resultType": "complete", "_meta": {META + "serverInfo": {"name": name, "version": version}}, **more}}
            if method == "server/discover":
                return self.send(200, result(supportedVersions=[VERSION], capabilities={"tools": {}}, instructions=instructions(), ttlMs=60_000, cacheScope="private"))
            if method == "tools/list":
                return self.send(200, result(tools=[{"name": n, "description": t[0], "inputSchema": t[1], "outputSchema": t[2]} for n, t in sorted(tools.items())], ttlMs=60_000, cacheScope="private"))
            if method != "tools/call":
                return self.refuse(404, -32601, "Method not found", id_)
            tool, given = tools.get(params.get("name")), params.get("arguments") or {}
            if not tool or not isinstance(given, dict):
                return self.refuse(400, -32602, "There is no such tool", id_)
            self.work(tool[3], given, result)

        def work(self, act, given, result):
            """Do the work while the line stays open. If the other side hangs up, the work is stopped."""
            gone, out = threading.Event(), {}

            def go():
                try:
                    text, full, ok = act(given, gone.is_set)
                    out.update(content=[{"type": "text", "text": text}], structuredContent=full, isError=not ok)
                except Exception as error:
                    out.update(content=[{"type": "text", "text": f"{type(error).__name__}: {error}"}], isError=True)
            worker = threading.Thread(target=go, daemon=True)
            self.close_connection = True
            try:
                self.send_response(200)
                for k, v in {"Content-Type": "text/event-stream", "Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "close"}.items():
                    self.send_header(k, v)
                self.end_headers()
                worker.start()
                while worker.is_alive():
                    if select.select([self.connection], [], [], .1)[0] and not self.connection.recv(1, socket.MSG_PEEK):
                        raise ConnectionResetError
                    worker.join(.4)
                    self.wfile.write(b":\n\n")
                    self.wfile.flush()
                self.wfile.write(b"event: message\ndata: " + json.dumps(result(**out), ensure_ascii=False).encode() + b"\n\n")
            except OSError:
                gone.set()

    house = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    house.daemon_threads = True
    threading.Thread(target=house.serve_forever, daemon=True).start()
    return house.server_port


# ---------- Using software that somebody opened ----------

class Unreachable(Exception):
    pass


class HungUp(Exception):
    """The person pressed Stop."""


class Connection:
    def __init__(self, name, url, key="", only=None):
        self.name, self.url, self.key, self.only = name, urlsplit(url), key, only
        self.version, self.session, self.at, self.found, self.lock = None, None, 0.0, None, threading.Lock()
        if self.url.scheme != "https" and self.url.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError(f"{name} must have an https address")

    def ask(self, method, params, stopped=lambda: False, patience=30, more=None):
        """One request. The answer comes at once, or on a line that stays open while the software works."""
        modern = self.version != LEGACY
        if modern:
            params = {**params, "_meta": {META + "protocolVersion": VERSION, META + "clientInfo": {"name": "Nucle", "version": "1.0"}, META + "clientCapabilities": {}}}
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}
        if modern:
            headers |= {"MCP-Protocol-Version": VERSION, "Mcp-Method": method, **({"Mcp-Name": header(params["name"])} if "name" in params else {}), **(more or {})}
        elif method != "initialize":
            headers |= {"MCP-Protocol-Version": self.agreed, **({"Mcp-Session-Id": self.session} if self.session else {})}
        note = method.startswith("notifications/")
        line = (http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection)(self.url.hostname, self.url.port, timeout=10)
        try:
            line.request("POST", (self.url.path or "/") + (f"?{self.url.query}" if self.url.query else ""), json.dumps({"jsonrpc": "2.0", **({} if note else {"id": 1}), "method": method, "params": params}).encode(), headers)
            line.sock.settimeout(patience if method != "tools/call" else 30)
            end, reply = time.time() + patience, line.getresponse()
            if note:
                return {}
            self.session = self.session or (reply.getheader("Mcp-Session-Id") if not modern else None)
            answer = None
            if (reply.getheader("Content-Type") or "").startswith("text/event-stream"):
                data = []
                while answer is None:
                    if stopped():
                        raise HungUp
                    if time.time() > end:
                        raise Unreachable(f"{self.name} did not finish in time")
                    raw = reply.readline()
                    if not raw:
                        raise Unreachable(f"{self.name} hung up before it finished")
                    raw = raw.rstrip(b"\r\n")
                    if raw.startswith(b"data:"):
                        data.append(raw[5:].removeprefix(b" "))
                    elif not raw and data:
                        message, data = json.loads(b"\n".join(data)), []
                        if message.get("id") == 1 and ("result" in message or "error" in message):
                            answer = message
            else:
                body = reply.read(70_000_000)
                try:
                    answer = json.loads(body)
                    assert isinstance(answer, dict)
                except (ValueError, AssertionError):
                    raise Unreachable(f"{self.name} answered {reply.status} without a message") from None
            if answer.get("error"):
                error = Unreachable(f"{self.name}: {str(answer['error'].get('message'))[:300]}")
                error.code = answer["error"].get("code")
                raise error
            if answer["result"].get("resultType", "complete") != "complete":
                raise Unreachable(f"{self.name} asked for something that Nucle cannot give it")
            return answer["result"]
        except (OSError, http.client.HTTPException, KeyError, AttributeError) as error:
            raise Unreachable(f"{self.name} could not be reached ({type(error).__name__})") from None
        finally:
            line.close()

    def learn(self):
        """What the server offers, looked up again after a minute. None when it cannot be reached."""
        with self.lock:
            if time.time() - self.at < 60:
                return self.found
            self.at = time.time()
            try:
                hello = None
                if self.version != LEGACY:
                    try:
                        hello, self.version = self.ask("server/discover", {}, patience=10), VERSION
                    except Unreachable as error:
                        if self.version or getattr(error, "code", None) in (HEADER_WRONG, VERSION_WRONG, -32021):
                            raise
                        self.version = LEGACY  # Older software, which begins with a greeting.
                if hello is None:
                    self.session = None
                    hello = self.ask("initialize", {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "Nucle", "version": "1.0"}}, patience=10)
                    self.agreed = hello.get("protocolVersion", LEGACY)
                    self.ask("notifications/initialized", {})
                tools, page = [], {}
                for _ in range(20):
                    some = self.ask("tools/list", page, patience=10)
                    tools += some["tools"]
                    if some.get("nextCursor") is None:
                        break
                    page = {"cursor": some["nextCursor"]}
                tools = [t for t in tools if (self.only is None or t["name"] in self.only) and self.fields(t) is not None]
                self.found = {"instructions": hello.get("instructions") or "", "tools": {t["name"]: t for t in tools}}
            except (Unreachable, KeyError, TypeError, ValueError) as error:
                print(f"MCP: {self.name} is not connected: {error}", file=sys.stderr)
                self.found, self.version = None, None
            return self.found

    @staticmethod
    def fields(tool):
        """The arguments that must also be sent as headers: {path: name}. None when a tool describes them wrongly, so that it is left out."""
        good, all_marks = {}, json.dumps(tool.get("inputSchema") or {}).count('"x-mcp-header":')

        def walk(schema, path):
            for k, v in (schema.get("properties") or {}).items():
                if not isinstance(v, dict):
                    continue
                if "x-mcp-header" in v:
                    mark = v["x-mcp-header"]
                    if not isinstance(mark, str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", mark) or v.get("type") not in ("string", "integer", "boolean"):
                        return
                    good[(*path, k)] = mark
                walk(v, (*path, k))
        walk(tool.get("inputSchema") or {}, ())
        return good if len(good) == all_marks and len({m.lower() for m in good.values()}) == len(good) else None

    def call(self, name, arguments, stopped=lambda: False, patience=900):
        """Use one tool. Returns the result as the protocol describes it."""
        more, tool = {}, ((self.learn() or {}).get("tools") or {}).get(name)
        if not tool:
            raise Unreachable(f"{self.name} has no tool called {name}")
        for path, mark in self.fields(tool).items():
            value = arguments
            for k in path:
                value = value.get(k) if isinstance(value, dict) else None
            if value is not None:
                more[f"Mcp-Param-{mark}"] = header(value)
        return self.ask("tools/call", {"name": name, "arguments": arguments}, stopped, patience, more)


def said(result):
    """The words in a result."""
    text = "\n".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")
    return text or json.dumps(result.get("structuredContent"), ensure_ascii=False)


def simple(schema):
    """A tool's description in the plain form that every AI model accepts."""
    keep = {"type", "description", "properties", "required", "items", "enum"}
    if not isinstance(schema, dict):
        return {}
    out = {k: v for k, v in schema.items() if k in keep}
    if isinstance(out.get("type"), list):
        out["type"] = next((t for t in out["type"] if t != "null"), "string")
    if "properties" in out:
        out["properties"] = {k: simple(v) for k, v in out["properties"].items()}
    if "items" in out:
        out["items"] = simple(out["items"]) or {"type": "string"}
    for way in ("anyOf", "oneOf"):
        if way in schema and "type" not in out:
            out = {**simple(next((s for s in schema[way] if s.get("type") != "null"), {})), **out}
    return out or {"type": "string"}
