"""Serve the local explorer and collect the customer's feature choices."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile


class ExplorerHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory="/explorer", **kwargs)

    def do_POST(self):
        review = {
            "/customer-review": (67, "customer-review.json"),
            "/partner-review": (43, "partner-review.json"),
            "/customer-follow-ups": (4, "customer-follow-ups.json"),
        }.get(self.path)
        if review is None:
            self.send_error(404)
            return
        question_count, filename = review
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError
            answers = json.loads(self.rfile.read(length))
            expected = {str(number) for number in range(1, question_count + 1)}
            if not isinstance(answers, dict) or set(answers) != expected:
                raise ValueError
            if any(answer not in ("Yes", "No") for answer in answers.values()):
                raise ValueError
        except ValueError:
            self.send_error(400, "Provide one Yes or No answer for each question")
            return
        with tempfile.NamedTemporaryFile(mode="w", dir="/responses", delete=False) as output:
            json.dump(answers, output, indent=2)
        Path(output.name).replace(Path("/responses") / filename)
        self.send_response(204)
        self.end_headers()


ThreadingHTTPServer(("", 8080), ExplorerHandler).serve_forever()
