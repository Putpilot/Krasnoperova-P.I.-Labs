package main

import (
	"compress/gzip"
	"io"
	"log"
	"net/http"
	"path/filepath"
	"strings"
	"time"
)

type gzipResponseWriter struct {
	io.Writer
	http.ResponseWriter
}

func (w gzipResponseWriter) Write(b []byte) (int, error) {
	return w.Writer.Write(b)
}

func isCompressible(path string) bool {
	ext := strings.ToLower(filepath.Ext(path))
	if path == "/" || ext == "" {
		return true
	}
	switch ext {
	case ".html", ".css", ".js", ".svg", ".json":
		return true
	default:
		return false
	}
}

func main() {
	files := http.FileServer(http.Dir("public"))

	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/thirdparty/") {
			time.Sleep(1 * time.Second)
		}

		ext := strings.ToLower(filepath.Ext(r.URL.Path))
		if r.URL.Path == "/" || ext == ".html" || ext == "" {
			w.Header().Set("Cache-Control", "no-cache")
		} else {
			w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
		}

		w.Header().Add("Vary", "Accept-Encoding")

		if isCompressible(r.URL.Path) && strings.Contains(r.Header.Get("Accept-Encoding"), "gzip") {
			w.Header().Set("Content-Encoding", "gzip")
			w.Header().Del("Content-Length")
			gz := gzip.NewWriter(w)
			defer gz.Close()
			files.ServeHTTP(gzipResponseWriter{Writer: gz, ResponseWriter: w}, r)
			return
		}

		files.ServeHTTP(w, r)
	})

	log.Println("сайт: http://localhost:3000")
	log.Fatal(http.ListenAndServe(":3000", handler))
}
