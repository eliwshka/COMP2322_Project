COMP2322 Project 1 - Multi-thread Web Server (Python)
======================================================

1) Project Structure
--------------------
COMP2322_Project/
|- server.py              # Multi-threaded web server (socket + threading)
|- README.txt             # This instruction file
|- www/
|  |- index.html          # Sample HTML file
|  |- sample.txt          # Sample text file
`- logs/
   `- server.log          # Created automatically when server runs


2) Requirements
---------------
- Python 3.8+ (recommended: Python 3.10 or newer)
- No external packages are required


3) How to Run Locally (127.0.0.1 with a non-80 port)
-----------------------------------------------------
From the project directory:

    python3 server.py --host 127.0.0.1 --port 8080 --root www --log logs/server.log

Notes:
- Port 8080 is used instead of port 80 (as required).
- You can choose any other non-80 port, for example 8000, 8888, 9090.


4) Access from Browser
----------------------
Open these URLs:

- http://127.0.0.1:8080/
- http://127.0.0.1:8080/sample.txt


5) Quick Functional Tests with curl
-----------------------------------
GET text file:

    curl -i http://127.0.0.1:8080/sample.txt

HEAD request:

    curl -I http://127.0.0.1:8080/sample.txt

GET missing file (should return 404 File Not Found):

    curl -i http://127.0.0.1:8080/not_exists.html

Bad request test (unsupported method -> 400 Bad Request):

    curl -i -X POST http://127.0.0.1:8080/sample.txt

Forbidden path traversal test (should return 403 Forbidden):

    curl -i --path-as-is http://127.0.0.1:8080/../server.py

Connection: close (non-persistent):

    curl -i -H "Connection: close" http://127.0.0.1:8080/sample.txt

Connection: keep-alive (persistent preference):

    curl -i -H "Connection: keep-alive" http://127.0.0.1:8080/sample.txt

If-Modified-Since test (304 Not Modified):
1. First, get Last-Modified from response headers:

    curl -I http://127.0.0.1:8080/sample.txt

2. Copy the Last-Modified value and send:

    curl -i -H "If-Modified-Since: <paste Last-Modified value>" http://127.0.0.1:8080/sample.txt

If file has not changed, server returns:
- HTTP/1.1 304 Not Modified


6) Supported Features
---------------------
- Built from scratch using Python basic sockets (no HTTPServer class).
- Multi-threaded architecture:
  - Main thread accepts connections.
  - A worker thread handles requests on each accepted connection.
- Supports HTTP methods:
  - GET (text and image/binary files)
  - HEAD
- Supports exactly these response statuses:
  - 200 OK
  - 400 Bad Request
  - 403 Forbidden
  - 404 File Not Found
  - 304 Not Modified
- Handles headers:
  - Last-Modified
  - If-Modified-Since
  - Connection (keep-alive / close)
- Request logging:
  - One line per request in logs/server.log
  - Format: client IP | access time | requested file | response type


7) Stop the Server
------------------
Press CTRL+C in the terminal running the server.
