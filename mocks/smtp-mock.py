# Mock of the SMTP server of Shopizer (see README.md). Shopizer's default configuration sends its emails to Gmail
# (smtps://smtp.gmail.com:465, with placeholder credentials), an external service: conf/email.properties points the
# API to this mock instead, on 127.0.0.1:2525, without authentication. It answers the commands of SMTP (RFC 5321) and
# accepts every email, which it discards.
#
# Like an SMTP server, it closes a connection on which the client sends nothing for a while (here DATA_TIMEOUT seconds
# during the content of an email, IDLE_TIMEOUT seconds between commands). Shopizer 3.2.5 sends DATA, then no content
# (writing the email fails in the API, see README.md), then QUIT, which an SMTP server reads as part of the content:
# the timeout ends these connections, and the requests of the API that send an email end with an error, instead of
# waiting forever (JavaMail has no timeout in Shopizer's configuration).
import socketserver

HOST, PORT = '127.0.0.1', 2525
DATA_TIMEOUT = 2
IDLE_TIMEOUT = 60


class SMTPHandler(socketserver.StreamRequestHandler):
    def reply(self, line):
        self.wfile.write(line.encode() + b'\r\n')
        self.wfile.flush()

    def handle(self):
        self.request.settimeout(IDLE_TIMEOUT)
        try:
            self.reply('220 localhost RESTgym SMTP mock')
            while True:
                line = self.rfile.readline()
                if not line:
                    return
                command = line.decode(errors='replace').strip().split(' ', 1)[0].upper()
                if command in ('EHLO', 'HELO'):
                    self.reply('250 localhost' if command == 'HELO' else '250-localhost\r\n250-8BITMIME\r\n250 SIZE 33554432')
                elif command in ('MAIL', 'RCPT', 'RSET', 'NOOP'):
                    self.reply('250 OK')
                elif command == 'DATA':
                    self.reply('354 End data with <CR><LF>.<CR><LF>')
                    self.request.settimeout(DATA_TIMEOUT)
                    while True:
                        data_line = self.rfile.readline()
                        if not data_line:
                            return
                        if data_line in (b'.\r\n', b'.\n'):
                            break
                    self.request.settimeout(IDLE_TIMEOUT)
                    self.reply('250 OK: message accepted')
                elif command == 'QUIT':
                    self.reply('221 Bye')
                    return
                else:
                    self.reply('502 Command not implemented')
        except OSError:        # timeout or connection closed by the client
            return


class ThreadingSMTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


ThreadingSMTPServer((HOST, PORT), SMTPHandler).serve_forever()
