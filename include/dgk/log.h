/* dgk/log.h - one-line messages: stderr on the desktop; on DOS, COM1
 * (115200 8N1, polled) when the DGK_SERIAL environment variable is 1 or a
 * test is running, where Loop A reads them. Lines the harness looks for
 * start with a tag ("FW-STAT ..."). On DOS a line whose tag ends -ERROR or
 * -FAIL goes to stderr too, so a player sees why the game stopped: at once
 * while the screen is closed, else held (the last four) until it closes. */
#ifndef DGK_LOG_H
#define DGK_LOG_H

void dgk_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void dgk_log_serial(int on);          /* force COM1 on or off (DOS) */
void dgk_log_screen(int open);        /* the screen opened (1) or closed (0): app.c's */
int  dgk_log_is_error(const char *line); /* its tag (to the first space) ends -ERROR or -FAIL */

#endif
