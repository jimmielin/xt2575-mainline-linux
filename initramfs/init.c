// SPDX-License-Identifier: GPL-2.0
/*
 * Bring-up init for the XT2575 mainline kernel. Freestanding (no libc):
 * raw aarch64 system calls only, so it builds with nothing but clang/lld.
 *
 * Everything is reported through /dev/kmsg. With console=tty0 that shows
 * on the framebuffer console, and with pstore console enabled it survives
 * the restart, so the next Android boot can read it from
 * /sys/fs/pstore/console-ramoops-0.
 *
 * Steps: mount the pseudo filesystems; report kernel, command line,
 * bootconfig, CPUs, memory, framebuffer, watchdog and the tail of the
 * previous boot's pstore console; with "xtbars=1", draw colour bars to
 * check the framebuffer's pixel format; bring up the USB serial gadget (below); send
 * a heartbeat every 15 s for "xthold=" seconds (kernel command line,
 * default 120); then restart with the "bootloader" command, which the
 * kernel's escape driver turns into a fastboot landing.
 *
 * USB: there is no clock driver yet, so the USB controller only works if
 * the bootloader left its clocks running, and touching it with a clock
 * gated would hang the bus (and with it the whole SoC, past any escape).
 * The T-PHY and MTU3 drivers are therefore modules, loaded only after the
 * clock registers, read through /dev/mem, show the USB clocks enabled.
 * "xtusb=off" skips the USB step, "xtusb=force" loads the modules whatever
 * the registers say. Once /dev/ttyGS0 exists, a child process copies the
 * kernel log (from its start, then following) to it, so the host sees it on
 * /dev/ttyACM*, and another child runs a small command shell on the same
 * port (type "help"). The shell's "hold" command moves the restart deadline.
 *
 * Busybox: if the ramdisk carries /bin/busybox, init links its applets into
 * /bin at start, and the command shell's "sh" command runs busybox ash on
 * the same port (as a login shell, so /etc/profile applies); leaving ash
 * returns to the command shell. The command shell stays the default because
 * the host scripts drive it line by line.
 *
 * Self-test: with "xtcheck=1", init checks CPUs, idle states, timers,
 * cpufreq, watchdog, PMUs and caches at 50 s of uptime and restarts into
 * fastboot at 70 s if all pass, or 20 s later per number of the first
 * failing check (see xtcheck()). This reports through the USB timeline on
 * a device tree that gives no console at all.
 *
 * Root filesystem: with "xtroot=<GPT partition name>", init waits
 * "xtrootwait=" seconds (default 10) for the command shell's "stay", then
 * loads the UFS drivers, mounts that partition (ext4) and hands PID 1 over
 * to its /sbin/init (see switch_root() for the marker that keeps a hung
 * hand-over from repeating). Without it, or if anything on the way fails,
 * the bring-up environment carries on as before.
 */

typedef unsigned long size_t;
typedef long ssize_t;

#define AT_FDCWD	-100
#define O_RDONLY	0
#define O_WRONLY	1
#define O_RDWR		2

#define SYS_dup3	24
#define SYS_ioctl	29
#define SYS_mkdirat	34
#define SYS_unlinkat	35
#define SYS_umount2	39
#define SYS_mount	40
#define SYS_faccessat	48
#define SYS_openat	56
#define SYS_close	57
#define SYS_getdents64	61
#define SYS_read	63
#define SYS_write	64
#define SYS_pwrite64	68
#define SYS_sync	81
#define SYS_exit	93
#define SYS_nanosleep	101
#define SYS_reboot	142
#define SYS_kill	129
#define SYS_rt_sigaction 134
#define SYS_setpgid	154
#define SYS_getpgid	155
#define SYS_setsid	157
#define SYS_munmap	215
#define SYS_clone	220
#define SYS_execve	221
#define SYS_mmap	222
#define SYS_wait4	260
#define SYS_finit_module 273
#define SYS_renameat2	276

#define O_NOCTTY	0x100
#define O_SYNC		0x101000
#define PROT_READ	1
#define PROT_WRITE	2
#define MAP_SHARED	1
#define SIGKILL		9
#define SIGCHLD		17
#define EIO		5
#define EPIPE		32

#define REBOOT_MAGIC1	0xfee1dead
#define REBOOT_MAGIC2	672274793
#define REBOOT_RESTART2	0xa1b2c3d4

/*
 * Every restart init makes asks for the bootloader: the escape driver turns
 * a plain orderly restart into a normal boot, which would bring this same
 * slot A image straight back.
 */
static void restart_to_fastboot(void);

static long sc6(long n, long a, long b, long c, long d, long e, long f)
{
	register long x8 __asm__("x8") = n;
	register long x0 __asm__("x0") = a;
	register long x1 __asm__("x1") = b;
	register long x2 __asm__("x2") = c;
	register long x3 __asm__("x3") = d;
	register long x4 __asm__("x4") = e;
	register long x5 __asm__("x5") = f;

	__asm__ volatile("svc #0"
			 : "+r"(x0)
			 : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
			 : "memory");
	return x0;
}
#define sc(n, a, b, c) sc6(n, (long)(a), (long)(b), (long)(c), 0, 0, 0)

static void restart_to_fastboot(void)
{
	sc6(SYS_reboot, REBOOT_MAGIC1, REBOOT_MAGIC2, REBOOT_RESTART2,
	    (long)"bootloader", 0, 0);
}

/* The compiler may emit calls to these even when freestanding. */
void *memset(void *d, int c, size_t n)
{
	unsigned char *p = d;

	while (n--)
		*p++ = (unsigned char)c;
	return d;
}

void *memcpy(void *d, const void *s, size_t n)
{
	unsigned char *p = d;
	const unsigned char *q = s;

	while (n--)
		*p++ = *q++;
	return d;
}

static int sprefix(const char *s, const char *pre)
{
	while (*pre)
		if (*s++ != *pre++)
			return 0;
	return 1;
}

static long kmsg = -1;

/* Appends to a fixed buffer; returns the new length. */
static size_t cat(char *buf, size_t len, size_t cap, const char *s)
{
	while (*s && len + 1 < cap)
		buf[len++] = *s++;
	buf[len] = 0;
	return len;
}

static size_t catu(char *buf, size_t len, size_t cap, unsigned long v)
{
	char tmp[24];
	int i = 0;

	do {
		tmp[i++] = '0' + v % 10;
		v /= 10;
	} while (v);
	while (i && len + 1 < cap)
		buf[len++] = tmp[--i];
	buf[len] = 0;
	return len;
}

/* One kmsg record per call; "<5>" is KERN_NOTICE, shown on the console. */
static void logs(const char *a, const char *b)
{
	char line[512];
	size_t n = 0;

	n = cat(line, n, sizeof(line), "<5>xt2575-init: ");
	n = cat(line, n, sizeof(line), a);
	if (b)
		n = cat(line, n, sizeof(line), b);
	if (kmsg >= 0)
		sc(SYS_write, kmsg, line, n);
}

static size_t catx(char *buf, size_t len, size_t cap, unsigned long v)
{
	static const char hex[] = "0123456789abcdef";
	int shift;

	len = cat(buf, len, cap, "0x");
	for (shift = 28; shift >= 0 && len + 1 < cap; shift -= 4)
		buf[len++] = hex[(v >> shift) & 0xf];
	buf[len] = 0;
	return len;
}

static void logu(const char *a, unsigned long v, const char *b)
{
	char num[24];

	catu(num, 0, sizeof(num), v);
	{
		char line[256];
		size_t n = cat(line, 0, sizeof(line), a);

		n = cat(line, n, sizeof(line), num);
		if (b)
			cat(line, n, sizeof(line), b);
		logs(line, 0);
	}
}

static char filebuf[256 * 1024];

static long readfile(const char *path)
{
	long fd = sc(SYS_openat, AT_FDCWD, path, O_RDONLY);
	long total = 0, r;

	if (fd < 0)
		return fd;
	while (total < (long)sizeof(filebuf) - 1) {
		r = sc(SYS_read, fd, filebuf + total, sizeof(filebuf) - 1 - total);
		if (r <= 0)
			break;
		total += r;
	}
	sc(SYS_close, fd, 0, 0);
	filebuf[total] = 0;
	return total;
}

/*
 * Logs a file line by line with a tag. If maxlines is non-zero and the file
 * is longer, only its last maxlines lines are logged.
 */
static void logfile(const char *tag, const char *path, int maxlines)
{
	long n = readfile(path);
	char *p, *start, *end;
	int lines = 0, skip = 0;
	char head[128];

	if (n < 0) {
		size_t k = cat(head, 0, sizeof(head), tag);

		k = cat(head, k, sizeof(head), ": cannot read ");
		cat(head, k, sizeof(head), path);
		logs(head, 0);
		return;
	}
	for (p = filebuf; *p; p++)
		if (*p == '\n')
			lines++;
	if (n && filebuf[n - 1] != '\n')
		lines++;
	if (maxlines && lines > maxlines)
		skip = lines - maxlines;

	start = filebuf;
	while (*start) {
		end = start;
		while (*end && *end != '\n')
			end++;
		if (skip) {
			skip--;
		} else {
			char c = *end;
			size_t k;

			*end = 0;
			k = cat(head, 0, sizeof(head), tag);
			cat(head, k, sizeof(head), ": ");
			logs(head, start);
			*end = c;
		}
		start = *end ? end + 1 : end;
	}
}

static void writefile(const char *path, const char *s)
{
	long fd = sc(SYS_openat, AT_FDCWD, path, O_WRONLY);
	size_t n = 0;

	if (fd < 0)
		return;
	while (s[n])
		n++;
	sc(SYS_write, fd, s, n);
	sc(SYS_close, fd, 0, 0);
}

static void sleep_s(long s)
{
	long ts[2] = { s, 0 };

	sc(SYS_nanosleep, ts, 0, 0);
}

static unsigned long parse_u(const char *s, unsigned long dflt)
{
	unsigned long v = 0;

	if (!s || *s < '0' || *s > '9')
		return dflt;
	while (*s >= '0' && *s <= '9')
		v = v * 10 + (*s++ - '0');
	return v;
}

/*
 * Colour bars at the bottom of the first framebuffer page, top to bottom:
 * red, green, blue, white, each written as a8r8g8b8 with opaque alpha. If
 * red and blue appear swapped, the format is a8b8g8r8.
 */
#define FB_W		1600
#define FB_H		2560
#define FB_STRIDE	(FB_W * 4)
#define BAR_H		100

static unsigned int fbrow[FB_W];
/* "xtbars=1": draw the bars (they cover the last lines of the console). */
static unsigned long bars;

static void draw_bars(void)
{
	static const unsigned int colours[] = {
		0xffff0000, 0xff00ff00, 0xff0000ff, 0xffffffff,
	};
	long fd = sc(SYS_openat, AT_FDCWD, "/dev/fb0", O_RDWR);
	int b, y, x;

	if (fd < 0) {
		logu("cannot open /dev/fb0: errno ", -fd, 0);
		return;
	}
	for (b = 0; b < 4; b++) {
		for (x = 0; x < FB_W; x++)
			fbrow[x] = colours[b];
		for (y = 0; y < BAR_H; y++) {
			long row = FB_H - (4 - b) * BAR_H + y;

			sc6(SYS_pwrite64, fd, (long)fbrow, sizeof(fbrow),
			    row * FB_STRIDE, 0, 0);
		}
	}
	sc(SYS_close, fd, 0, 0);
}

static void mkdir_p(const char *path)
{
	sc(SYS_mkdirat, AT_FDCWD, path, 0755);
}

static void do_mount(const char *src, const char *dst, const char *type)
{
	long r;

	mkdir_p(dst);
	r = sc6(SYS_mount, (long)src, (long)dst, (long)type, 0, 0, 0);
	if (r < 0 && r != -16 /* EBUSY: already mounted */) {
		char msg[128];
		size_t k = cat(msg, 0, sizeof(msg), "mount ");

		k = cat(msg, k, sizeof(msg), dst);
		k = cat(msg, k, sizeof(msg), " failed, errno ");
		catu(msg, k, sizeof(msg), -r);
		logs(msg, 0);
	}
}

static void list_dir(const char *tag, const char *path)
{
	static char dbuf[4096];
	long fd = sc(SYS_openat, AT_FDCWD, path, O_RDONLY | 0x4000 /* O_DIRECTORY */);
	long n, off;

	if (fd < 0) {
		logs(tag, ": (cannot open)");
		return;
	}
	while ((n = sc(SYS_getdents64, fd, dbuf, sizeof(dbuf))) > 0) {
		for (off = 0; off < n;) {
			unsigned short reclen = *(unsigned short *)(dbuf + off + 16);
			const char *name = dbuf + off + 19;

			if (name[0] != '.') {
				char line[160];
				size_t k = cat(line, 0, sizeof(line), tag);

				k = cat(line, k, sizeof(line), ": ");
				cat(line, k, sizeof(line), name);
				logs(line, 0);
			}
			off += reclen;
		}
	}
	sc(SYS_close, fd, 0, 0);
}

static int count_prefix_lines(const char *path, const char *pre)
{
	char *p = filebuf;
	int count = 0;

	if (readfile(path) < 0)
		return -1;
	while (*p) {
		if (sprefix(p, pre))
			count++;
		while (*p && *p != '\n')
			p++;
		if (*p)
			p++;
	}
	return count;
}

/* Reads one 32-bit register through /dev/mem; returns 0 or -errno. */
static long mmio_read(long memfd, unsigned long pa, unsigned int *val)
{
	long p = sc6(SYS_mmap, 0, 4096, PROT_READ, MAP_SHARED, memfd,
		     pa & ~0xfffUL);

	if (p < 0 && p > -4096)
		return p;
	*val = *(volatile unsigned int *)(p + (pa & 0xfff));
	return 0;
}

/*
 * Clock state the USB controller depends on, as left by the bootloader.
 * Register layout from the MT6835 vendor clock driver: apmixedsys at
 * 0x1000c000 (UNIVPLL_CON0 bit 0 = PLL enabled), topckgen at 0x10000000
 * (CLK_CFG_n bits marked "pdn" = mux output gated), pericfg_ao at
 * 0x11036000 (clock-gate status registers, bit set = clock gated).
 * "required" entries feed the device side (MAC and IP port control); the
 * others are only needed by the host side or the frame counter.
 */
static const struct usb_clk_check {
	const char *name;
	unsigned long pa;
	unsigned int mask, want;
	int required;
} usb_clk_checks[] = {
	{ "univpll enabled", 0x1000c308, 1u << 0, 1u << 0, 1 },
	{ "usb_sel mux on", 0x10000060, 1u << 31, 0, 1 },
	{ "ssusb_xhci_sel mux on", 0x10000070, 1u << 7, 0, 0 },
	{ "peri usb_frmcnt gate open", 0x11036010, 1u << 31, 0, 0 },
	{ "peri usb_sys gate open", 0x11036014, 1u << 1, 0, 1 },
	{ "peri usb_xhci gate open", 0x11036014, 1u << 2, 0, 0 },
};

/* Returns 1 if every required USB clock is running. */
static int usb_clocks_ok(void)
{
	long memfd = sc(SYS_openat, AT_FDCWD, "/dev/mem", O_RDONLY | O_SYNC);
	unsigned int i, val;
	int ok = 1;

	if (memfd < 0) {
		logu("usb: cannot open /dev/mem: errno ", -memfd, 0);
		return 0;
	}
	for (i = 0; i < sizeof(usb_clk_checks) / sizeof(usb_clk_checks[0]); i++) {
		const struct usb_clk_check *c = &usb_clk_checks[i];
		char line[160];
		size_t k;
		long r = mmio_read(memfd, c->pa, &val);
		int good = !r && (val & c->mask) == c->want;

		k = cat(line, 0, sizeof(line), "usb: ");
		k = cat(line, k, sizeof(line), c->name);
		k = cat(line, k, sizeof(line), ": ");
		k = cat(line, k, sizeof(line), r ? "read failed" : good ? "yes" : "NO");
		k = cat(line, k, sizeof(line), " (");
		k = catx(line, k, sizeof(line), c->pa);
		k = cat(line, k, sizeof(line), " = ");
		k = catx(line, k, sizeof(line), r ? 0 : val);
		cat(line, k, sizeof(line), c->required ? ", required)" : ")");
		logs(line, 0);
		if (c->required && !good)
			ok = 0;
	}
	sc(SYS_close, memfd, 0, 0);
	return ok;
}

static int load_module(const char *path)
{
	long fd = sc(SYS_openat, AT_FDCWD, path, O_RDONLY);
	long r;

	if (fd < 0) {
		logs("modules: cannot open ", path);
		return -1;
	}
	r = sc(SYS_finit_module, fd, "", 0);
	sc(SYS_close, fd, 0, 0);
	if (r < 0 && r != -17 /* EEXIST */) {
		char msg[160];
		size_t k = cat(msg, 0, sizeof(msg), "modules: loading ");

		k = cat(msg, k, sizeof(msg), path);
		k = cat(msg, k, sizeof(msg), " failed, errno ");
		catu(msg, k, sizeof(msg), -r);
		logs(msg, 0);
		return -1;
	}
	logs("modules: loaded ", path);
	return 0;
}

/* Returns 0, or the failing write's result (negative errno, or 0). */
static long writeall(long fd, const char *s, size_t n)
{
	while (n) {
		long w = sc(SYS_write, fd, s, n);

		if (w <= 0)
			return w;
		s += w;
		n -= w;
	}
	return 0;
}

/*
 * Child process: copy every /dev/kmsg record, from the oldest still in the
 * buffer, to /dev/ttyGS0 as "[seconds.micro] text" lines, then keep
 * following. Writes block while the host has the port closed and the gadget's
 * buffer is full, which only stalls this process.
 */
static void kmsg_forward(void)
{
	static char rec[8192];
	static char out[8400];
	long tty = -1, in;
	int i;

	for (i = 0; i < 60 && tty < 0; i++) {
		tty = sc(SYS_openat, AT_FDCWD, "/dev/ttyGS0", O_RDWR | O_NOCTTY);
		if (tty < 0)
			sleep_s(1);
	}
	if (tty < 0) {
		logs("usb: /dev/ttyGS0 did not appear within 60 s", 0);
		return;
	}
	logs("usb: forwarding the kernel log to /dev/ttyGS0", 0);
	in = sc(SYS_openat, AT_FDCWD, "/dev/kmsg", O_RDONLY);
	if (in < 0)
		return;
	for (;;) {
		long n = sc(SYS_read, in, rec, sizeof(rec) - 1);
		unsigned long ts = 0, frac;
		char *p, *msg;
		size_t k;
		int field = 0;

		if (n == -EPIPE)	/* records overwritten; carry on */
			continue;
		if (n <= 0) {
			sleep_s(1);
			continue;
		}
		rec[n] = 0;
		/* "prio,seq,usec,flags[,...];text\n" plus " KEY=value" lines */
		for (p = rec; *p && *p != ';'; p++) {
			if (*p == ',')
				field++;
			else if (field == 2 && *p >= '0' && *p <= '9')
				ts = ts * 10 + (*p - '0');
		}
		if (!*p)
			continue;
		msg = p + 1;
		for (p = msg; *p && *p != '\n'; p++)
			;
		*p = 0;
		k = cat(out, 0, sizeof(out), "[");
		k = catu(out, k, sizeof(out), ts / 1000000);
		k = cat(out, k, sizeof(out), ".");
		for (frac = 100000; frac; frac /= 10)
			k = catu(out, k, sizeof(out), ts / frac % 10);
		k = cat(out, k, sizeof(out), "] ");
		k = cat(out, k, sizeof(out), msg);
		k = cat(out, k, sizeof(out), "\n");
		/*
		 * EIO: the tty was hung up (USB disconnect); a fresh open works
		 * again, and output queues until the host reconnects.
		 */
		while (writeall(tty, out, k) == -EIO) {
			sc(SYS_close, tty, 0, 0);
			while ((tty = sc(SYS_openat, AT_FDCWD, "/dev/ttyGS0",
					 O_RDWR | O_NOCTTY)) < 0)
				sleep_s(1);
		}
	}
}

/* ---- Command shell on /dev/ttyGS0 ---- */

#define HOLD_FILE	"/xt2575-hold"
#define STAY_FILE	"/xt2575-stay"

static long shtty = -1;
/* Kernel parameter "xtshell=<tty>" moves the shell elsewhere (e.g. QEMU). */
static const char *shell_dev = "/dev/ttyGS0";

static size_t slen(const char *s)
{
	size_t n = 0;

	while (s[n])
		n++;
	return n;
}

static void out(const char *s)
{
	writeall(shtty, s, slen(s));
}

static void outx(unsigned long v)
{
	char b[24];

	catx(b, 0, sizeof(b), v);
	out(b);
}

static void outu(unsigned long v)
{
	char b[24];

	catu(b, 0, sizeof(b), v);
	out(b);
}

static void out_err(const char *what, long r)
{
	out(what);
	out(": errno ");
	outu(-r);
	out("\n");
}

static int parse_num(const char *s, unsigned long *v)
{
	unsigned long x = 0;
	int base = 10, any = 0;

	if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
		base = 16;
		s += 2;
	}
	for (; *s; s++, any = 1) {
		int d;

		if (*s >= '0' && *s <= '9')
			d = *s - '0';
		else if (base == 16 && *s >= 'a' && *s <= 'f')
			d = *s - 'a' + 10;
		else if (base == 16 && *s >= 'A' && *s <= 'F')
			d = *s - 'A' + 10;
		else
			return 0;
		x = x * base + d;
	}
	*v = x;
	return any;
}

static int parse_num_prefix(const char *s, unsigned long *v)
{
	if (*s < '0' || *s > '9')
		return 0;
	*v = parse_u(s, 0);
	return 1;
}

static unsigned long uptime_s(void)
{
	if (readfile("/proc/uptime") < 0)
		return 0;
	return parse_u(filebuf, 0);
}

static void sh_cat(const char *path)
{
	long n = readfile(path);

	if (n < 0) {
		out_err(path, n);
		return;
	}
	writeall(shtty, filebuf, n);
	if (n && filebuf[n - 1] != '\n')
		out("\n");
}

static void sh_ls(const char *path)
{
	static char dbuf[4096];
	long fd = sc(SYS_openat, AT_FDCWD, path, O_RDONLY | 0x4000);
	long n, off;

	if (fd < 0) {
		out_err(path, fd);
		return;
	}
	while ((n = sc(SYS_getdents64, fd, dbuf, sizeof(dbuf))) > 0) {
		for (off = 0; off < n;) {
			unsigned short reclen = *(unsigned short *)(dbuf + off + 16);
			unsigned char type = *(unsigned char *)(dbuf + off + 18);
			const char *name = dbuf + off + 19;

			if (!(name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2])))) {
				out(type == 4 ? "d " : type == 10 ? "l " : "- ");
				out(name);
				out("\n");
			}
			off += reclen;
		}
	}
	sc(SYS_close, fd, 0, 0);
}

static void sh_write(const char *path, const char *text)
{
	long fd = sc(SYS_openat, AT_FDCWD, path, O_WRONLY);
	long r;

	if (fd < 0) {
		out_err(path, fd);
		return;
	}
	{
		/* "\n" in the text becomes a newline (sysctls want one). */
		static char tbuf[1024];
		size_t i = 0;

		for (; *text && i < sizeof(tbuf) - 1; text++) {
			if (text[0] == '\\' && text[1] == 'n') {
				tbuf[i++] = '\n';
				text++;
			} else {
				tbuf[i++] = *text;
			}
		}
		r = sc(SYS_write, fd, tbuf, i);
	}
	sc(SYS_close, fd, 0, 0);
	if (r < 0)
		out_err("write", r);
}

/* 32-bit register access through /dev/mem, one page mapped at a time. */
static void sh_mem(unsigned long pa, unsigned long count, int write, unsigned int val)
{
	long fd = sc(SYS_openat, AT_FDCWD, "/dev/mem",
		     (write ? O_RDWR : O_RDONLY) | O_SYNC);
	unsigned long i;

	if (fd < 0) {
		out_err("/dev/mem", fd);
		return;
	}
	pa &= ~3UL;
	for (i = 0; i < count; i++) {
		unsigned long a = pa + 4 * i;
		long p = sc6(SYS_mmap, 0, 4096, PROT_READ | (write ? PROT_WRITE : 0),
			     MAP_SHARED, fd, a & ~0xfffUL);
		volatile unsigned int *r;

		if (p < 0 && p > -4096) {
			out_err("mmap", p);
			break;
		}
		r = (volatile unsigned int *)(p + (a & 0xfff));
		if (write)
			*r = val;
		outx(a);
		out(": ");
		outx(*r);
		out("\n");
		sc(SYS_munmap, p, 4096, 0);
	}
	sc(SYS_close, fd, 0, 0);
}

/*
 * Read-only I2C access through /dev/i2c-<bus>: one write of the register
 * number, then a repeated-start read of count bytes (I2C_RDWR).
 */
static void sh_i2c_read(unsigned long bus, unsigned long addr, unsigned long reg,
			unsigned long count)
{
	struct i2c_msg_k {
		unsigned short addr, flags, len;
		unsigned char *buf;
	} msgs[2];
	struct {
		struct i2c_msg_k *msgs;
		unsigned int nmsgs;
	} data;
	static unsigned char rbuf[256];
	unsigned char wbuf[1];
	char path[32];
	unsigned long i;
	long fd, r;

	catu(path, cat(path, 0, sizeof(path), "/dev/i2c-"), sizeof(path), bus);
	fd = sc(SYS_openat, AT_FDCWD, path, O_RDWR);
	if (fd < 0) {
		out_err(path, fd);
		return;
	}
	if (count < 1 || count > sizeof(rbuf))
		count = 1;
	wbuf[0] = reg;
	msgs[0].addr = addr;
	msgs[0].flags = 0;
	msgs[0].len = 1;
	msgs[0].buf = wbuf;
	msgs[1].addr = addr;
	msgs[1].flags = 1;	/* I2C_M_RD */
	msgs[1].len = count;
	msgs[1].buf = rbuf;
	data.msgs = msgs;
	data.nmsgs = 2;
	r = sc(SYS_ioctl, fd, 0x0707 /* I2C_RDWR */, &data);
	sc(SYS_close, fd, 0, 0);
	if (r < 0) {
		out_err("I2C_RDWR", r);
		return;
	}
	for (i = 0; i < count; i++) {
		outx(reg + i);
		out(": ");
		outx(rbuf[i]);
		out("\n");
	}
}

#define BUSYBOX		"/bin/busybox"

/* Run a program and wait for it; returns its wait status, or -1. */
static long run_wait(const char *path, char *const argv[], char *const envp[])
{
	long pid = sc6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
	int status = 0;

	if (pid == 0) {
		sc(SYS_execve, path, argv, envp);
		sc(SYS_exit, 127, 0, 0);
	}
	if (pid < 0 || sc6(SYS_wait4, pid, (long)&status, 0, 0, 0, 0) < 0)
		return -1;
	return status;
}

static char *const bb_env[] = {
	"PATH=/bin", "HOME=/", "TERM=vt102", "SHELL=/bin/sh", 0
};

/* Link every busybox applet into /bin (no-op without busybox). */
static void busybox_install(void)
{
	static char *const argv[] = { BUSYBOX, "--install", "-s", "/bin", 0 };
	long fd = sc(SYS_openat, AT_FDCWD, BUSYBOX, O_RDONLY);

	if (fd < 0)
		return;
	sc(SYS_close, fd, 0, 0);
	if (run_wait(BUSYBOX, argv, bb_env))
		logs("busybox: --install failed", 0);
	else
		logs("busybox: applets linked into /bin", 0);
}

/*
 * Signals the command shell must survive: it is the session leader of its
 * tty, so ^C, ^\ or ^Z typed while it is in the foreground would otherwise
 * kill or stop it, taking the foreground back from ash sends it SIGTTOU, and
 * a hangup (USB disconnect) sends it SIGHUP.
 */
static const int jc_signals[] = {
	1 /* SIGHUP */, 2 /* SIGINT */, 3 /* SIGQUIT */, 20 /* SIGTSTP */, 21 /* SIGTTIN */,
	22 /* SIGTTOU */
};

static void set_jc_signals(long handler)
{
	/* struct sigaction: handler, flags, restorer, mask */
	long act[4] = { handler, 0, 0, 0 };
	size_t i;

	for (i = 0; i < sizeof(jc_signals) / sizeof(jc_signals[0]); i++)
		sc6(SYS_rt_sigaction, jc_signals[i], (long)act, 0, 8, 0, 0);
}

/*
 * "sh": busybox ash on the shell's tty, as the foreground process group of
 * the command shell's session (so ^C and job control work), with echo back
 * on for programs that read the tty without line editing. ash must not lead
 * the session: when a session leader exits, the kernel hangs up its
 * controlling tty, which would kill every open file on it, the kernel log
 * forwarder's included. Afterwards the command shell takes the foreground
 * and its terminal settings back.
 */
static void sh_busybox(void)
{
	static char *const argv[] = { "-sh", 0 };
	unsigned int tio[9];
	int saved = !sc(SYS_ioctl, shtty, 0x5401 /* TCGETS */, tio);
	long pid = sc6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
	int status = 0, pg;

	if (pid == 0) {
		long fd;

		sc(SYS_setpgid, 0, 0, 0);
		pg = (int)sc(SYS_getpgid, 0, 0, 0);
		sc(SYS_ioctl, shtty, 0x5410 /* TIOCSPGRP */, &pg);
		set_jc_signals(0 /* SIG_DFL */);
		for (fd = 0; fd < 3; fd++)
			if (fd != shtty)
				sc(SYS_dup3, shtty, fd, 0);
		if (saved) {
			unsigned int t[9];

			memcpy(t, tio, sizeof(t));
			/* ECHO ECHOE ECHOK ECHOCTL ECHOKE */
			t[3] |= 0x8u | 0x10u | 0x20u | 0x200u | 0x800u;
			sc(SYS_ioctl, 0, 0x5402 /* TCSETS */, t);
		}
		sc(SYS_execve, BUSYBOX, argv, bb_env);
		out("cannot run " BUSYBOX "\n");
		sc(SYS_exit, 127, 0, 0);
	}
	if (pid < 0) {
		out_err("fork", pid);
		return;
	}
	/* Also here, so the order of parent and child does not matter. */
	pg = (int)pid;
	sc(SYS_setpgid, pid, pid, 0);
	sc(SYS_ioctl, shtty, 0x5410 /* TIOCSPGRP */, &pg);
	sc6(SYS_wait4, pid, (long)&status, 0, 0, 0, 0);
	pg = (int)sc(SYS_getpgid, 0, 0, 0);
	sc(SYS_ioctl, shtty, 0x5410 /* TIOCSPGRP */, &pg);
	if (saved)
		sc(SYS_ioctl, shtty, 0x5402 /* TCSETS */, tio);
	out("back in the command shell\n");
}

static void sh_help(void)
{
	out("commands:\n"
	    "  cat <file>            print a file\n"
	    "  ls <dir>              list a directory\n"
	    "  w <file> <text>       write text to a file (\\n for a newline)\n"
	    "  peek <addr> [count]   read 32-bit registers\n"
	    "  poke <addr> <value>   write a 32-bit register, then read it back\n"
	    "  insmod <file.ko>      load a module\n"
	    "  i2cr <bus> <addr> <reg> [count]  read I2C registers (8-bit reg)\n"
	    "  sh                    busybox ash on this port (exit returns here)\n"
	    "  hold <seconds>        restart that many seconds from now\n"
	    "  stay                  do not switch to the root filesystem (xtroot=)\n"
	    "  uptime                seconds since boot\n"
	    "  reboot                restart now (into fastboot)\n");
}

static void sh_exec(char *line)
{
	char *argv[5] = { 0 };
	int argc = 0;
	char *p = line;
	unsigned long a, b;

	/* "w <file> <text>": the text keeps its spaces, so take it whole. */
	while (*p == ' ' || *p == '\t')
		p++;
	if (p[0] == 'w' && (p[1] == ' ' || p[1] == '\t')) {
		char *f = p + 1, *e;

		while (*f == ' ' || *f == '\t')
			f++;
		for (e = f; *e && *e != ' ' && *e != '\t'; e++)
			;
		if (*e) {
			*e++ = 0;
			while (*e == ' ' || *e == '\t')
				e++;
		}
		if (!*f)
			out("missing argument; try help\n");
		else
			sh_write(f, e);
		return;
	}

	while (*p && argc < 5) {
		while (*p == ' ' || *p == '\t')
			p++;
		if (!*p)
			break;
		argv[argc++] = p;
		while (*p && *p != ' ' && *p != '\t')
			p++;
		if (*p)
			*p++ = 0;
	}
	if (!argc || argv[0][0] == '[')	/* a kernel-log line bounced back */
		return;

	if (sprefix(argv[0], "help") || argv[0][0] == '?')
		sh_help();
	else if (!argv[1] && (sprefix(argv[0], "cat") || sprefix(argv[0], "ls") ||
			      sprefix(argv[0], "peek") || sprefix(argv[0], "poke") ||
			      sprefix(argv[0], "insmod") || sprefix(argv[0], "hold")))
		out("missing argument; try help\n");
	else if (sprefix(argv[0], "cat"))
		sh_cat(argv[1]);
	else if (sprefix(argv[0], "ls"))
		sh_ls(argv[1]);
	else if (sprefix(argv[0], "peek") && parse_num(argv[1], &a))
		sh_mem(a, argv[2] && parse_num(argv[2], &b) && b && b <= 1024 ? b : 1, 0, 0);
	else if (sprefix(argv[0], "poke") && argv[2] && parse_num(argv[1], &a) &&
		 parse_num(argv[2], &b))
		sh_mem(a, 1, 1, (unsigned int)b);
	else if (sprefix(argv[0], "i2cr") && argv[3] && parse_num(argv[1], &a) &&
		 parse_num(argv[2], &b)) {
		unsigned long reg, cnt = 1;

		if (argv[4])
			parse_num(argv[4], &cnt);
		if (parse_num(argv[3], &reg))
			sh_i2c_read(a, b, reg, cnt);
		else
			out("bad register\n");
	} else if (sprefix(argv[0], "insmod"))
		out(load_module(argv[1]) ? "failed (see log)\n" : "ok\n");
	else if (sprefix(argv[0], "hold") && parse_num(argv[1], &a)) {
		char buf[24];
		long fd;

		catu(buf, 0, sizeof(buf), uptime_s() + a);
		fd = sc6(SYS_openat, AT_FDCWD, (long)HOLD_FILE,
			 O_WRONLY | 0x40 /* O_CREAT */ | 0x200 /* O_TRUNC */,
			 0644, 0, 0);
		if (fd >= 0) {
			writeall(fd, buf, slen(buf));
			sc(SYS_close, fd, 0, 0);
			out("restart at uptime ");
			out(buf);
			out(" s\n");
		} else {
			out_err(HOLD_FILE, fd);
		}
	} else if (sprefix(argv[0], "stay")) {
		long fd = sc6(SYS_openat, AT_FDCWD, (long)STAY_FILE,
			      O_WRONLY | 0x40 /* O_CREAT */, 0644, 0, 0);

		if (fd >= 0) {
			sc(SYS_close, fd, 0, 0);
			out("staying in the bring-up environment\n");
		} else {
			out_err(STAY_FILE, fd);
		}
	} else if (argv[0][0] == 's' && argv[0][1] == 'h' && !argv[0][2]) {
		sh_busybox();
	} else if (sprefix(argv[0], "uptime")) {
		outu(uptime_s());
		out("\n");
	} else if (sprefix(argv[0], "reboot")) {
		out("restarting\n");
		sc(SYS_sync, 0, 0, 0);
		restart_to_fastboot();
	} else
		out("unknown command or bad argument; try help\n");
}

/* Child process: read lines from /dev/ttyGS0 and run them. */
/*
 * Open the shell's tty (waiting up to "tries" seconds for it to appear), make
 * it this session's controlling terminal, and turn echo off.
 */
static int shell_open(int tries)
{
	int i;

	for (i = 0; i < tries && shtty < 0; i++) {
		shtty = sc(SYS_openat, AT_FDCWD, shell_dev, O_RDWR | O_NOCTTY);
		if (shtty < 0)
			sleep_s(1);
	}
	if (shtty < 0)
		return -1;
	sc(SYS_ioctl, shtty, 0x540e /* TIOCSCTTY */, 0);
	{
		/*
		 * No echo: until the host puts its end in raw mode, it echoes
		 * what it receives, and an echo here would bounce that back.
		 * struct termios: four 32-bit flag words (lflag is the fourth),
		 * then c_line and c_cc[19].
		 */
		unsigned int tio[9];

		if (!sc(SYS_ioctl, shtty, 0x5401 /* TCGETS */, tio)) {
			tio[3] &= ~(0x8u | 0x10u | 0x20u | 0x40u | 0x200u | 0x800u);
			sc(SYS_ioctl, shtty, 0x5402 /* TCSETS */, tio);
		}
	}
	return 0;
}

static void shell(void)
{
	static char buf[1024];
	size_t len = 0;

	/* Lead a session with the tty as its controlling terminal (see "sh"). */
	set_jc_signals(1 /* SIG_IGN */);
	sc(SYS_setsid, 0, 0, 0);
	if (shell_open(60))
		return;
	logs("command shell on ", shell_dev);
	for (;;) {
		long n = sc(SYS_read, shtty, buf + len, sizeof(buf) - 1 - len);
		size_t i2, start = 0;

		if (n == 0 || n == -EIO) {
			/*
			 * The tty was hung up (USB disconnect): reads return 0
			 * and it is no longer our controlling terminal. A fresh
			 * open works again.
			 */
			sc(SYS_close, shtty, 0, 0);
			shtty = -1;
			len = 0;
			shell_open(1 << 30);
			continue;
		}
		if (n < 0) {
			sleep_s(1);
			continue;
		}
		len += n;
		for (i2 = 0; i2 < len; i2++) {
			if (buf[i2] == '\n' || buf[i2] == '\r') {
				buf[i2] = 0;
				sh_exec(buf + start);
				start = i2 + 1;
			}
		}
		if (start) {
			memcpy(buf, buf + start, len - start);
			len -= start;
		}
		if (len >= sizeof(buf) - 1)
			len = 0;	/* overlong line: drop it */
	}
}

static void usb_bringup(const char *mode)
{
	long pid, fd;

	if (mode && sprefix(mode, "off")) {
		logs("usb: skipped (xtusb=off)", 0);
		return;
	}
	/*
	 * Once the kernel's clock driver owns the USB clocks, the drivers
	 * enable them themselves (and the kernel may already have gated the
	 * ones the bootloader left on), so the register check is only
	 * informational.
	 */
	fd = sc(SYS_openat, AT_FDCWD, "/sys/kernel/debug/clk/peraop_usb_sys", O_RDONLY);
	if (fd >= 0)
		sc(SYS_close, fd, 0, 0);
	if (usb_clocks_ok()) {
		/* bootloader state: the USB clocks are running */
	} else if (fd >= 0) {
		logs("usb: the clock driver manages the USB clocks; loading the USB drivers", 0);
	} else {
		if (!(mode && sprefix(mode, "force"))) {
			logs("usb: required clocks not running; not loading the USB drivers", 0);
			return;
		}
		logs("usb: xtusb=force: loading the USB drivers anyway", 0);
	}
	if (load_module("/xt2575/modules/phy-mtk-tphy.ko") ||
	    load_module("/xt2575/modules/mtu3.ko"))
		return;
	/* What the drivers made of the clocks and the controller. */
	sleep_s(1);
	usb_clocks_ok();
	logfile("udc", "/sys/class/udc/11201000.usb/state", 0);

	pid = sc6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
	if (pid == 0) {
		kmsg_forward();
		sc(SYS_exit, 0, 0, 0);
	}
	if (pid < 0)
		logu("usb: fork failed: errno ", -pid, 0);
}

/* ---- Switching to the root filesystem on UFS ---- */

/*
 * Marker on the new root: written just before init hands over, removed by a
 * unit in the new root once its boot got far enough (a login prompt on the
 * USB console). If init finds it at the next boot, the previous hand-over
 * never got there (a hang, which only a forced power-off ends), so init
 * stays in the bring-up environment once, renaming the marker to
 * ROOT_FAILED; the boot after that tries again.
 */
#define NEWROOT		"/newroot"
#define ROOT_TRYING	NEWROOT "/.xt2575-trying"
#define ROOT_FAILED	NEWROOT "/.xt2575-failed"

/*
 * SIGKILL every user process but this one (the bring-up shell, busybox ash,
 * the log forwarder and anything started from them). Not kill(-1): that
 * also reaches kernel threads that accept signals, such as the USB
 * mass-storage gadget's worker, which exits on any signal and leaves the
 * gadget unable to answer the host. Kernel threads have an empty cmdline.
 */
static void kill_user_processes(void)
{
	static char dbuf[4096];
	long fd = sc(SYS_openat, AT_FDCWD, "/proc", O_RDONLY | 0x4000 /* O_DIRECTORY */);
	long n, off;

	if (fd < 0)
		return;
	while ((n = sc(SYS_getdents64, fd, dbuf, sizeof(dbuf))) > 0) {
		for (off = 0; off < n;) {
			unsigned short reclen = *(unsigned short *)(dbuf + off + 16);
			const char *ent = dbuf + off + 19;
			unsigned long pid = parse_u(ent, 0);
			char path[40];
			size_t k;

			off += reclen;
			if (pid <= 1)
				continue;
			k = cat(path, 0, sizeof(path), "/proc/");
			k = cat(path, k, sizeof(path), ent);
			cat(path, k, sizeof(path), "/cmdline");
			if (readfile(path) > 0)
				sc(SYS_kill, pid, SIGKILL, 0);
		}
	}
	sc(SYS_close, fd, 0, 0);
}

static int exists(const char *path)
{
	return sc6(SYS_faccessat, AT_FDCWD, (long)path, 0 /* F_OK */, 0, 0, 0) == 0;
}

/*
 * Find the block device whose GPT partition name is "name"; on success the
 * node ("/dev/sdc73") is in "dev".
 */
static int find_partition(const char *name, char *dev, size_t cap)
{
	static char dbuf[8192];
	long fd = sc(SYS_openat, AT_FDCWD, "/sys/class/block",
		     O_RDONLY | 0x4000 /* O_DIRECTORY */);
	long n, off;
	int found = 0;

	if (fd < 0)
		return 0;
	while (!found && (n = sc(SYS_getdents64, fd, dbuf, sizeof(dbuf))) > 0) {
		for (off = 0; off < n && !found;) {
			unsigned short reclen = *(unsigned short *)(dbuf + off + 16);
			const char *ent = dbuf + off + 19;
			char path[96], want[80];
			size_t k;

			off += reclen;
			if (ent[0] == '.')
				continue;
			k = cat(path, 0, sizeof(path), "/sys/class/block/");
			k = cat(path, k, sizeof(path), ent);
			cat(path, k, sizeof(path), "/uevent");
			k = cat(want, 0, sizeof(want), "\nPARTNAME=");
			k = cat(want, k, sizeof(want), name);
			cat(want, k, sizeof(want), "\n");
			if (readfile(path) > 0) {
				const char *p;

				/* Every uevent line starts after a newline but the first. */
				for (p = filebuf; *p; p++)
					if (sprefix(p, want)) {
						found = 1;
						break;
					}
			}
			if (found) {
				k = cat(dev, 0, cap, "/dev/");
				cat(dev, k, cap, ent);
			}
		}
	}
	sc(SYS_close, fd, 0, 0);
	return found;
}

/* True if the file reads back as exactly "want" plus an optional newline. */
static int file_is(const char *path, const char *want)
{
	long n = readfile(path);

	if (n > 0 && filebuf[n - 1] == '\n')
		filebuf[--n] = 0;
	if (n < 0)
		return 0;
	for (long i = 0; ; i++) {
		if (filebuf[i] != want[i])
			return 0;
		if (!want[i])
			return 1;
	}
}

/* True if the file can be read and holds a number above zero. */
static int file_positive(const char *path)
{
	unsigned long v;

	return readfile(path) > 0 && parse_num_prefix(filebuf, &v) && v > 0;
}

/*
 * "xtcheck=1": self-test for a device tree that leaves the tablet without a
 * console (no USB, no display). Returns 0 if every check passes, otherwise
 * the number of the first failing one; the caller encodes that in the time
 * until the restart into fastboot, which the host can see on USB. Run it
 * once the firmware allows CPU idle (40 s after power-on).
 */
static unsigned long xtcheck(void)
{
	static const char *const names[] = {
		"all eight CPUs online",
		"system timer is the broadcast timer",
		"PSCI idle states described",
		"CPUs have entered idle states",
		"cpufreq policies for both clusters",
		"TOPRGU watchdog registered",
		"PMUs for both clusters",
		"cache geometry from the DT",
		"booted the minimal DT (no topckgen node)",
	};
	int ok[9];
	unsigned long i;

	ok[0] = file_is("/sys/devices/system/cpu/online", "0-7");
	ok[1] = file_is("/sys/devices/system/clockevents/broadcast/current_device",
			"mtk-clkevt");
	ok[2] = file_is("/sys/devices/system/cpu/cpu0/cpuidle/state2/name",
			"cluster-off-l") &&
		file_is("/sys/devices/system/cpu/cpu6/cpuidle/state2/name",
			"cluster-off-b");
	ok[3] = file_positive("/sys/devices/system/cpu/cpu0/cpuidle/state1/usage") &&
		file_positive("/sys/devices/system/cpu/cpu6/cpuidle/state1/usage");
	ok[4] = file_positive("/sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq") &&
		file_positive("/sys/devices/system/cpu/cpufreq/policy6/cpuinfo_max_freq");
	ok[5] = file_is("/sys/class/watchdog/watchdog0/identity", "mtk-wdt");
	ok[6] = readfile("/sys/bus/event_source/devices/armv8_cortex_a55/type") > 0 &&
		readfile("/sys/bus/event_source/devices/armv8_cortex_a76/type") > 0;
	ok[7] = file_is("/sys/devices/system/cpu/cpu0/cache/index2/size", "128K") &&
		file_is("/sys/devices/system/cpu/cpu6/cache/index2/size", "256K") &&
		file_is("/sys/devices/system/cpu/cpu6/cache/index3/shared_cpu_list", "0-7");
	ok[8] = file_is("/proc/device-tree/compatible", "lenovo,sycamore") &&
		readfile("/proc/device-tree/soc/clock-controller@10000000/compatible") < 0;

	for (i = 0; i < 9; i++)
		logs(ok[i] ? "xtcheck: pass: " : "xtcheck: FAIL: ", names[i]);
	for (i = 0; i < 9; i++)
		if (!ok[i])
			return i + 1;
	return 0;
}

/*
 * With "xtroot=<GPT partition name>", wait "xtrootwait=" seconds (default
 * 10) for a "stay" from the command shell, load the UFS drivers, mount the
 * partition (ext4) and hand PID 1 over to its /sbin/init through busybox's
 * switch_root. The bring-up shell and log forwarder are stopped first so
 * the new init's getty can have the USB serial port. Returns only if it
 * did not switch; then the bring-up environment carries on as usual.
 */
static void switch_root(const char *part, unsigned long wait)
{
	static char *const argv[] = { "switch_root", NEWROOT, "/sbin/init", 0 };
	static char *const envp[] = { "TERM=vt102", 0 };
	char dev[48];
	unsigned long t;
	long r, fd;

	logs("root: switching to the root filesystem on partition ", part);
	logu("root: type \"stay\" within ", wait, " s to keep the bring-up shell");
	for (t = 0; t < wait; t++) {
		sleep_s(1);
		if (exists(STAY_FILE)) {
			logs("root: staying (\"stay\" given)", 0);
			return;
		}
	}
	if (load_module("/xt2575/modules/ufshcd-core.ko") ||
	    load_module("/xt2575/modules/ufshcd-pltfrm.ko") ||
	    load_module("/xt2575/modules/ufs-mediatek.ko"))
		return;
	/* The disk is scanned asynchronously after the host driver probes. */
	for (t = 0; t < 20 && !find_partition(part, dev, sizeof(dev)); t++)
		sleep_s(1);
	if (t == 20) {
		logs("root: no partition named ", part);
		return;
	}
	mkdir_p(NEWROOT);
	r = sc6(SYS_mount, (long)dev, (long)NEWROOT, (long)"ext4", 0, 0, 0);
	if (r < 0) {
		logu("root: mounting failed, errno ", -r, 0);
		return;
	}
	logs("root: mounted ", dev);
	if (exists(ROOT_TRYING)) {
		logs("root: the previous boot from this root did not report success; "
		     "staying this time (the next boot tries again)", 0);
		sc6(SYS_renameat2, AT_FDCWD, (long)ROOT_TRYING, AT_FDCWD,
		    (long)ROOT_FAILED, 0, 0);
		goto unmount;
	}
	if (!exists(NEWROOT "/sbin/init")) {
		logs("root: no /sbin/init on the root filesystem", 0);
		goto unmount;
	}
	if (exists(STAY_FILE)) {
		logs("root: staying (\"stay\" given)", 0);
		goto unmount;
	}
	fd = sc6(SYS_openat, AT_FDCWD, (long)ROOT_TRYING,
		 O_WRONLY | 0x40 /* O_CREAT */ | 0x200 /* O_TRUNC */, 0644, 0, 0);
	if (fd < 0) {
		logu("root: cannot write the boot marker, errno ", -fd, 0);
		goto unmount;
	}
	sc(SYS_close, fd, 0, 0);
	sc(SYS_sync, 0, 0, 0);

	/*
	 * busybox switch_root deletes the initramfs before it moves the new
	 * root over it, and as a guard refuses unless /init is a regular file
	 * (this init lives at /xt2575/init).
	 */
	fd = sc6(SYS_openat, AT_FDCWD, (long)"/init",
		 O_WRONLY | 0x40 /* O_CREAT */, 0755, 0, 0);
	if (fd >= 0)
		sc(SYS_close, fd, 0, 0);

	logs("root: handing over to /sbin/init", 0);
	kill_user_processes();
	while (sc6(SYS_wait4, -1, 0, 0, 0, 0, 0) > 0)
		;
	r = sc(SYS_execve, BUSYBOX, argv, envp);
	/* Only reached if busybox could not be run at all. */
	logu("root: switch_root failed, errno ", -r, "; restarting");
	sc(SYS_sync, 0, 0, 0);
	restart_to_fastboot();
	for (;;)
		sleep_s(3600);

unmount:
	sc(SYS_umount2, NEWROOT, 0, 0);
}

int main(int argc, char **argv, char **envp)
{
	unsigned long hold = 120, t, deadline;
	const char *usbmode = 0, *root = 0;
	unsigned long rootwait = 10, check = 0;
	int i;

	(void)argc;
	(void)argv;

	mkdir_p("/dev");
	do_mount("devtmpfs", "/dev", "devtmpfs");
	kmsg = sc(SYS_openat, AT_FDCWD, "/dev/kmsg", O_WRONLY);
	do_mount("proc", "/proc", "proc");
	/* /dev/kmsg writes are rate-limited by default and dropped silently. */
	writefile("/proc/sys/kernel/printk_devkmsg", "on\n");

	logs("=== XT2575 mainline bring-up init ===", 0);
	do_mount("sysfs", "/sys", "sysfs");
	do_mount("pstore", "/sys/fs/pstore", "pstore");
	do_mount("debugfs", "/sys/kernel/debug", "debugfs");

	for (i = 0; envp && envp[i]; i++)
		if (sprefix(envp[i], "xthold="))
			hold = parse_u(envp[i] + 7, hold);
		else if (sprefix(envp[i], "xtusb="))
			usbmode = envp[i] + 6;
		else if (sprefix(envp[i], "xtshell="))
			shell_dev = envp[i] + 8;
		else if (sprefix(envp[i], "xtbars="))
			bars = parse_u(envp[i] + 7, 0);
		else if (sprefix(envp[i], "xtroot="))
			root = envp[i] + 7;
		else if (sprefix(envp[i], "xtrootwait="))
			rootwait = parse_u(envp[i] + 11, rootwait);
		else if (sprefix(envp[i], "xtcheck="))
			check = parse_u(envp[i] + 8, 0);

	busybox_install();

	logfile("version", "/proc/version", 0);
	logfile("cmdline", "/proc/cmdline", 0);
	logfile("bootconfig", "/proc/bootconfig", 40);
	logu("cpus online: ", count_prefix_lines("/proc/cpuinfo", "processor"), 0);
	logfile("cpus", "/sys/devices/system/cpu/online", 0);
	logfile("meminfo", "/proc/meminfo", 0);
	logfile("lk boot mode", "/proc/device-tree/firmware/android/mode", 0);
	logfile("dtbo marker", "/proc/device-tree/chosen/xt2575,dtbo", 0);
	logfile("fb0", "/sys/class/graphics/fb0/name", 0);
	logfile("fb0 size", "/sys/class/graphics/fb0/virtual_size", 0);
	logfile("fb0 stride", "/sys/class/graphics/fb0/stride", 0);
	logfile("wdt state", "/sys/class/watchdog/watchdog0/state", 0);
	logfile("wdt timeout", "/sys/class/watchdog/watchdog0/timeout", 0);
	list_dir("pstore", "/sys/fs/pstore");
	logfile("prev console", "/sys/fs/pstore/console-ramoops-0", 60);

	if (bars) {
		draw_bars();
		logs("colour bars at the bottom, top to bottom: red, green, blue, white", 0);
	}

	usb_bringup(usbmode);

	{
		long pid = sc6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);

		if (pid == 0) {
			shell();
			sc(SYS_exit, 0, 0, 0);
		}
		if (pid < 0)
			logu("shell: fork failed: errno ", -pid, 0);
	}

	if (root && *root)
		switch_root(root, rootwait);

	logu("holding for ", hold, " s, then restarting (into fastboot)");

	/*
	 * Restart at the deadline (uptime in seconds). The shell's "hold"
	 * command replaces it by writing a new one to HOLD_FILE.
	 */
	deadline = uptime_s() + hold;
	if (check) {
		unsigned long fail;

		while (uptime_s() < 50)
			sleep_s(1);
		fail = xtcheck();
		deadline = 70 + 20 * fail;
		logu("xtcheck: first failure ", fail, " (0: none)");
		logu("xtcheck: restarting at uptime ", deadline, " s");
	}
	for (t = 0;; t++) {
		unsigned long now, v;

		sleep_s(1);
		if (readfile(HOLD_FILE) > 0 && parse_num_prefix(filebuf, &v) &&
		    v != deadline) {
			deadline = v;
			logu("new restart deadline: uptime ", deadline, " s");
		}
		now = uptime_s();
		if (now >= deadline)
			break;
		if (t % 60 == 59) {
			char line[128];
			size_t k = cat(line, 0, sizeof(line), "alive, uptime ");

			k = catu(line, k, sizeof(line), now);
			k = cat(line, k, sizeof(line), " s, restart in ");
			k = catu(line, k, sizeof(line), deadline - now);
			cat(line, k, sizeof(line), " s");
			logs(line, 0);
			logfile("udc state", "/sys/class/udc/11201000.usb/state", 0);
			if (bars)
				draw_bars();
		}
	}

	logs("restarting now", 0);
	sc(SYS_sync, 0, 0, 0);
	restart_to_fastboot();
	logs("reboot() returned; idling", 0);
	for (;;)
		sleep_s(3600);
}

/*
 * Process entry: the kernel puts argc at [sp], then argv, NULL, envp, NULL.
 */
__asm__(
	".text\n"
	".global _start\n"
	"_start:\n"
	"	ldr x0, [sp]\n"
	"	add x1, sp, #8\n"
	"	add x2, x1, x0, lsl #3\n"
	"	add x2, x2, #8\n"
	"	bl main\n"
	"	mov x8, #93\n"
	"	svc #0\n");
