package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func serve(t *testing.T, text string) (address string, asked *string) {
	asked = new(string)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		*asked = r.Header.Get("Range")
		http.ServeContent(w, r, "file", time.Time{}, strings.NewReader(text))
	}))
	t.Cleanup(s.Close)
	return s.URL, asked
}
