// OTA Updater (ZIP patch + NRO) for Mortal Kombat Trilogy Remake Switch (by Breno)
//
// Reads versions.ini from GitHub (or sdmc:/switch/mkt_remake/update_url.txt):
//   [mkt_remake]
//   version = 1.0.1
//   url     = https://github.com/<user>/<repo>/releases/download/v1.0.1/patch.zip
//   notes   = Correcoes e novos lutadores
//
// Supports BOTH full .zip patches (extracting .nro + .lua/.st/.def/.sff/.snd directly
// into sdmc:/switch/mkt_remake/) and standalone .nro updates.
// Needs sockets (socketInitializeDefault), libcurl (-lcurl), and zlib (-lz).
#pragma once
#include <switch.h>
#include <curl/curl.h>
#include <zlib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>

#ifndef NXU_MANIFEST
#define NXU_MANIFEST "https://raw.githubusercontent.com/SEU_USUARIO/mkt-remake-switch/main/versions.ini"
#endif
#define NXU_CONFIG_DIR "sdmc:/config/mkt-remake-nx"
#define NXU_CONFIG NXU_CONFIG_DIR "/update.ini"

typedef struct {
	char version[32], url[512], notes[256];
} NxuInfo;

typedef struct {
	char *p;
	size_t n, cap;
} NxuBuf;

static size_t nxu_mem_write(char *data, size_t size, size_t n, void *ud) {
	NxuBuf *b = ud;
	size_t len = size * n;
	if (b->n + len + 1 > b->cap) return 0;
	memcpy(b->p + b->n, data, len);
	b->n += len;
	b->p[b->n] = 0;
	return len;
}

static void nxu_trim(char *s) {
	char *p = s;
	while (*p == ' ' || *p == '\t') p++;
	memmove(s, p, strlen(p) + 1);
	size_t n = strlen(s);
	while (n && (s[n - 1] == ' ' || s[n - 1] == '\t' || s[n - 1] == '\r' || s[n - 1] == '\n')) s[--n] = 0;
}

static void nxu_get_manifest_url(const char *game_dir, char *out, size_t n) {
	snprintf(out, n, "%s", NXU_MANIFEST);
	if (!game_dir) return;
	char cfg[FS_MAX_PATH + 32];
	snprintf(cfg, sizeof cfg, "%s/update_url.txt", game_dir);
	FILE *f = fopen(cfg, "r");
	if (!f) return;
	char line[512];
	if (fgets(line, sizeof line, f)) {
		nxu_trim(line);
		if (strncmp(line, "http://", 7) == 0 || strncmp(line, "https://", 8) == 0) {
			snprintf(out, n, "%s", line);
		}
	}
	fclose(f);
}

static bool nxu_fetch_manifest(const char *game_dir, char *out, size_t n) {
	char url[512];
	nxu_get_manifest_url(game_dir, url, sizeof url);
	if (strstr(url, "SEU_USUARIO")) return false; // placeholder not configured yet
	NxuBuf b = { out, 0, n };
	out[0] = 0;
	CURL *c = curl_easy_init();
	if (!c) return false;
	curl_easy_setopt(c, CURLOPT_URL, url);
	curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 1L);
	curl_easy_setopt(c, CURLOPT_USERAGENT, "MKTRemakeSwitch-Updater/1.0");
	curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT, 3L);
	curl_easy_setopt(c, CURLOPT_TIMEOUT, 6L);
	curl_easy_setopt(c, CURLOPT_FAILONERROR, 1L);
	curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, nxu_mem_write);
	curl_easy_setopt(c, CURLOPT_WRITEDATA, &b);
	CURLcode r = curl_easy_perform(c);
	curl_easy_cleanup(c);
	return r == CURLE_OK && b.n > 0;
}

static bool nxu_lookup(const char *manifest, const char *app, NxuInfo *info) {
	memset(info, 0, sizeof *info);
	char sec[64] = "";
	const char *p = manifest;
	while (*p) {
		const char *e = strchr(p, '\n');
		size_t len = e ? (size_t)(e - p) : strlen(p);
		char line[700];
		snprintf(line, sizeof line, "%.*s", (int)(len < sizeof line ? len : sizeof line - 1), p);
		nxu_trim(line);
		if (line[0] == '[') {
			char *end = strchr(line, ']');
			if (end) { *end = 0; snprintf(sec, sizeof sec, "%s", line + 1); }
		} else if (line[0] != ';' && !strcasecmp(sec, app)) {
			char *eq = strchr(line, '=');
			if (eq) {
				*eq = 0;
				char *k = line, *v = eq + 1;
				nxu_trim(k);
				nxu_trim(v);
				if (!strcasecmp(k, "version")) snprintf(info->version, sizeof info->version, "%s", v);
				else if (!strcasecmp(k, "url")) snprintf(info->url, sizeof info->url, "%s", v);
				else if (!strcasecmp(k, "notes")) snprintf(info->notes, sizeof info->notes, "%s", v);
			}
		}
		if (!e) break;
		p = e + 1;
	}
	return info->version[0] && info->url[0];
}

static int nxu_cmp(const char *a, const char *b) {
	while (*a || *b) {
		long x = strtol(a, (char **)&a, 10), y = strtol(b, (char **)&b, 10);
		if (x != y) return x < y ? -1 : 1;
		while (*a && *a != '.') a++;
		while (*b && *b != '.') b++;
		if (*a == '.') a++;
		if (*b == '.') b++;
	}
	return 0;
}

static bool nxu_nro_assets(FILE *f, u32 *code_size, u64 *nacp_off) {
	u8 aset[0x38];
	if (fseek(f, 0x18, SEEK_SET) || fread(code_size, 4, 1, f) != 1) return false;
	if (fseek(f, *code_size, SEEK_SET) || fread(aset, sizeof aset, 1, f) != 1 || memcmp(aset, "ASET", 4)) return false;
	u64 size;
	memcpy(nacp_off, aset + 0x18, 8);
	memcpy(&size, aset + 0x20, 8);
	return size >= 0x4000;
}

static bool nxu_nro_version(const char *path, char *out, size_t n) {
	out[0] = 0;
	FILE *f = fopen(path, "rb");
	if (!f) return false;
	u32 code;
	u64 nacp;
	char v[17] = {0};
	bool ok = nxu_nro_assets(f, &code, &nacp) && !fseek(f, code + nacp + 0x3060, SEEK_SET) && fread(v, 16, 1, f) == 1;
	fclose(f);
	if (ok) snprintf(out, n, "%s", v);
	return ok && out[0];
}

static void nxu_read_installed_version(const char *game_dir, const char *self_nro, char *out, size_t n) {
	out[0] = 0;
	char vf[FS_MAX_PATH + 32];
	snprintf(vf, sizeof vf, "%s/version.txt", game_dir);
	FILE *f = fopen(vf, "r");
	if (f) {
		if (fgets(out, (int)n, f)) nxu_trim(out);
		fclose(f);
	}
	if (!out[0] && self_nro) nxu_nro_version(self_nro, out, n);
	if (!out[0]) snprintf(out, n, "1.0.0");
}

static void nxu_write_installed_version(const char *game_dir, const char *ver) {
	char vf[FS_MAX_PATH + 32];
	snprintf(vf, sizeof vf, "%s/version.txt", game_dir);
	FILE *f = fopen(vf, "w");
	if (f) {
		fprintf(f, "%s\n", ver);
		fclose(f);
	}
}

static bool nxu_nro_valid(const char *path) {
	FILE *f = fopen(path, "rb");
	if (!f) return false;
	char magic[4];
	u32 code;
	u64 nacp;
	bool ok = !fseek(f, 0x10, SEEK_SET) && fread(magic, 4, 1, f) == 1 && !memcmp(magic, "NRO0", 4) &&
		nxu_nro_assets(f, &code, &nacp);
	fclose(f);
	return ok;
}

typedef void (*NxuProgress)(double now, double total);

static int nxu_xfer(void *ud, curl_off_t dt, curl_off_t dn, curl_off_t ut, curl_off_t un) {
	(void)ut; (void)un;
	if (ud) ((NxuProgress)ud)((double)dn, (double)dt);
	return 0;
}

static size_t nxu_file_write(char *data, size_t size, size_t n, void *fp) {
	return fwrite(data, size, n, fp);
}

static bool nxu_download(const char *url, const char *dest, NxuProgress progress) {
	FILE *fp = fopen(dest, "wb");
	if (!fp) return false;
	CURL *c = curl_easy_init();
	curl_easy_setopt(c, CURLOPT_URL, url);
	curl_easy_setopt(c, CURLOPT_FOLLOWLOCATION, 1L);
	curl_easy_setopt(c, CURLOPT_USERAGENT, "MKTRemakeSwitch-Updater/1.0");
	curl_easy_setopt(c, CURLOPT_CONNECTTIMEOUT, 10L);
	curl_easy_setopt(c, CURLOPT_FAILONERROR, 1L);
	curl_easy_setopt(c, CURLOPT_WRITEFUNCTION, nxu_file_write);
	curl_easy_setopt(c, CURLOPT_WRITEDATA, fp);
	curl_easy_setopt(c, CURLOPT_NOPROGRESS, 0L);
	curl_easy_setopt(c, CURLOPT_XFERINFOFUNCTION, nxu_xfer);
	curl_easy_setopt(c, CURLOPT_XFERINFODATA, (void *)progress);
	curl_easy_setopt(c, CURLOPT_BUFFERSIZE, 256L * 1024);
	CURLcode r = curl_easy_perform(c);
	curl_easy_cleanup(c);
	bool ok = fclose(fp) == 0 && r == CURLE_OK;
	if (!ok) remove(dest);
	return ok;
}

static void nxu_mkdirs(const char *filepath) {
	char tmp[FS_MAX_PATH + 64];
	snprintf(tmp, sizeof tmp, "%s", filepath);
	for (char *p = tmp + 1; *p; p++) {
		if (*p == '/') {
			*p = 0;
			if (p[-1] != ':') mkdir(tmp, 0777);
			*p = '/';
		}
	}
}

static u16 nxu_u16(const u8 *p) { return (u16)p[0] | ((u16)p[1] << 8); }
static u32 nxu_u32(const u8 *p) {
	return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

// Extracts a standard ZIP patch (Stored or Deflate) into sdmc:/ (for paths starting with
// "switch/") or into game_dir (for relative paths). Uses zlib inflate (-MAX_WBITS).
static bool nxu_extract_zip(const char *zip_path, const char *game_dir, int *out_files) {
	FILE *zf = fopen(zip_path, "rb");
	if (!zf) return false;
	fseek(zf, 0, SEEK_END);
	long fsize = ftell(zf);
	if (fsize < 22) { fclose(zf); return false; }

	// Locate End of Central Directory (EOCD) signature 0x06054b50 in last 66 KiB
	long scan = fsize < 65557 ? fsize : 65557;
	u8 *tail = (u8 *)malloc((size_t)scan);
	if (!tail) { fclose(zf); return false; }
	fseek(zf, fsize - scan, SEEK_SET);
	if (fread(tail, 1, (size_t)scan, zf) != (size_t)scan) { free(tail); fclose(zf); return false; }

	long eocd = -1;
	for (long i = scan - 22; i >= 0; i--) {
		if (nxu_u32(tail + i) == 0x06054b50u) { eocd = i; break; }
	}
	if (eocd < 0) { free(tail); fclose(zf); return false; }

	u16 num_entries = nxu_u16(tail + eocd + 10);
	u32 cd_size = nxu_u32(tail + eocd + 12);
	u32 cd_off = nxu_u32(tail + eocd + 16);
	free(tail);

	u8 *cd = (u8 *)malloc(cd_size);
	if (!cd) { fclose(zf); return false; }
	if (fseek(zf, (long)cd_off, SEEK_SET) || fread(cd, 1, cd_size, zf) != cd_size) {
		free(cd); fclose(zf); return false;
	}

	static u8 inbuf[64 * 1024];
	static u8 outbuf[64 * 1024];
	u32 pos = 0;
	int extracted = 0;
	bool ok = true;

	for (u16 idx = 0; idx < num_entries && pos + 46 <= cd_size; idx++) {
		if (nxu_u32(cd + pos) != 0x02014b50u) { ok = false; break; }
		u16 method = nxu_u16(cd + pos + 10);
		u32 comp_sz = nxu_u32(cd + pos + 20);
		u16 name_len = nxu_u16(cd + pos + 28);
		u16 extra_len = nxu_u16(cd + pos + 30);
		u16 cmt_len = nxu_u16(cd + pos + 32);
		u32 lfh_off = nxu_u32(cd + pos + 42);
		if (pos + 46 + name_len + extra_len + cmt_len > cd_size) { ok = false; break; }

		char name[512];
		size_t nl = name_len < sizeof(name) - 1 ? name_len : sizeof(name) - 1;
		memcpy(name, cd + pos + 46, nl);
		name[nl] = 0;
		pos += 46 + name_len + extra_len + cmt_len;

		// Normalize backslashes & skip directories or unsafe paths
		for (size_t k = 0; k < nl; k++) if (name[k] == '\\') name[k] = '/';
		if (nl == 0 || name[nl - 1] == '/' || strstr(name, "..")) continue;

		// Read Local File Header to find exact data offset
		u8 lfh[30];
		if (fseek(zf, (long)lfh_off, SEEK_SET) || fread(lfh, 1, 30, zf) != 30 ||
			nxu_u32(lfh) != 0x04034b50u) { ok = false; break; }
		u32 data_off = lfh_off + 30 + nxu_u16(lfh + 26) + nxu_u16(lfh + 28);
		if (fseek(zf, (long)data_off, SEEK_SET)) { ok = false; break; }

		// Build destination path on SD card
		char dst[FS_MAX_PATH + 64];
		if (strncmp(name, "switch/", 7) == 0) {
			snprintf(dst, sizeof dst, "sdmc:/%s", name);
		} else {
			snprintf(dst, sizeof dst, "%s/%s", game_dir, name);
		}
		nxu_mkdirs(dst);

		char tmp_dst[FS_MAX_PATH + 80];
		snprintf(tmp_dst, sizeof tmp_dst, "%s.upd", dst);
		FILE *of = fopen(tmp_dst, "wb");
		if (!of) { ok = false; break; }

		bool entry_ok = true;
		if (method == 0) {
			u32 rem = comp_sz;
			while (rem > 0) {
				size_t chunk = rem < sizeof(inbuf) ? rem : sizeof(inbuf);
				if (fread(inbuf, 1, chunk, zf) != chunk || fwrite(inbuf, 1, chunk, of) != chunk) {
					entry_ok = false; break;
				}
				rem -= (u32)chunk;
			}
		} else if (method == 8) {
			z_stream zs;
			memset(&zs, 0, sizeof zs);
			if (inflateInit2(&zs, -MAX_WBITS) != Z_OK) {
				entry_ok = false;
			} else {
				u32 rem = comp_sz;
				int zret = Z_OK;
				while (rem > 0 && zret != Z_STREAM_END) {
					size_t chunk = rem < sizeof(inbuf) ? rem : sizeof(inbuf);
					if (fread(inbuf, 1, chunk, zf) != chunk) { entry_ok = false; break; }
					rem -= (u32)chunk;
					zs.next_in = inbuf;
					zs.avail_in = (uInt)chunk;
					do {
						zs.next_out = outbuf;
						zs.avail_out = sizeof(outbuf);
						zret = inflate(&zs, Z_NO_FLUSH);
						if (zret != Z_OK && zret != Z_STREAM_END && zret != Z_BUF_ERROR) {
							entry_ok = false; break;
						}
						size_t have = sizeof(outbuf) - zs.avail_out;
						if (have > 0 && fwrite(outbuf, 1, have, of) != have) {
							entry_ok = false; break;
						}
					} while (zs.avail_out == 0 && entry_ok);
				}
				inflateEnd(&zs);
			}
		} else {
			entry_ok = false;
		}

		if (fclose(of) != 0) entry_ok = false;
		if (!entry_ok) { remove(tmp_dst); ok = false; break; }
		remove(dst);
		if (rename(tmp_dst, dst) != 0) { remove(tmp_dst); ok = false; break; }
		extracted++;
	}

	free(cd);
	fclose(zf);
	if (out_files) *out_files = extracted;
	return ok && extracted > 0;
}

static bool nxu_copy_range(FILE *from, long start, long len, FILE *to) {
	static char buf[64 * 1024];
	if (fseek(from, start, SEEK_SET)) return false;
	while (len > 0) {
		size_t k = fread(buf, 1, len < (long)sizeof buf ? (size_t)len : sizeof buf, from);
		if (!k || fwrite(buf, 1, k, to) != k) return false;
		len -= k;
	}
	return true;
}

static bool nxu_install_nro(const char *downloaded, const char *target, bool keep_assets, const char *version) {
	if (!nxu_nro_valid(downloaded)) return false;
	char tmp[700];
	snprintf(tmp, sizeof tmp, "%s.new", target);
	bool ok;
	if (!keep_assets || !nxu_nro_valid(target)) {
		remove(tmp);
		ok = rename(downloaded, tmp) == 0;
	} else {
		FILE *nf = fopen(downloaded, "rb"), *of = fopen(target, "rb"), *out = fopen(tmp, "wb");
		u32 ncode, ocode;
		u64 onacp, nnacp;
		ok = nf && of && out && nxu_nro_assets(nf, &ncode, &nnacp) && nxu_nro_assets(of, &ocode, &onacp);
		if (ok) {
			fseek(of, 0, SEEK_END);
			long oend = ftell(of);
			ok = nxu_copy_range(nf, 0, ncode, out) && nxu_copy_range(of, ocode, oend - ocode, out);
			if (ok && version) {
				char v[16] = {0};
				snprintf(v, sizeof v, "%s", version);
				ok = !fseek(out, ncode + onacp + 0x3060, SEEK_SET) && fwrite(v, sizeof v, 1, out) == 1;
			}
		}
		if (nf) fclose(nf);
		if (of) fclose(of);
		if (out && fclose(out)) ok = false;
		remove(downloaded);
	}
	if (!ok || !nxu_nro_valid(tmp)) { remove(tmp); return false; }
	char old[720];
	snprintf(old, sizeof old, "%s.old", target);
	remove(old);
	if (rename(target, old) != 0) { remove(tmp); return false; }
	if (rename(tmp, target) != 0) { rename(old, target); return false; }
	remove(old);
	return true;
}

static long nxu_config_get(const char *key, long def) {
	FILE *f = fopen(NXU_CONFIG, "r");
	if (!f) return def;
	char line[200];
	long v = def;
	size_t kl = strlen(key);
	while (fgets(line, sizeof line, f)) {
		nxu_trim(line);
		if (!strncasecmp(line, key, kl)) {
			char *eq = strchr(line, '=');
			if (eq) v = strtol(eq + 1, NULL, 10);
		}
	}
	fclose(f);
	return v;
}

static void nxu_config_set_checked(long auto_on) {
	mkdir("sdmc:/config", 0777);
	mkdir(NXU_CONFIG_DIR, 0777);
	FILE *f = fopen(NXU_CONFIG, "w");
	if (!f) return;
	fprintf(f, "; MKT Remake Switch (by Breno) - atualizacoes OTA (auto = 0 desativa)\nauto = %ld\nlast_check = %ld\n",
		auto_on, (long)time(NULL));
	fclose(f);
}
