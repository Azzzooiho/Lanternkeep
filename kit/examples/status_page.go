// A status page for Lanternkeep, in Go. Needs only the standard library.
// Copy StatusPage into your project and add it to your own server.
package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"net/http"
	"os"
	"runtime"
	"time"
)

type Check struct {
	ID        string `json:"id"`
	Label     string `json:"label"`
	Status    string `json:"status"` // ok, degraded, down or unknown
	Message   string `json:"message,omitempty"`
	Affects   string `json:"affects,omitempty"`
	Try       string `json:"try,omitempty"`
	CheckedAt string `json:"checked_at,omitempty"`
}

type Metric struct {
	ID    string  `json:"id"`
	Label string  `json:"label"`
	Value float64 `json:"value"`
	Unit  string  `json:"unit,omitempty"`
}

type Status struct {
	Contract    int      `json:"contract"`
	ID          string   `json:"id"` // never change this
	Name        string   `json:"name"`
	Status      string   `json:"status"`
	Summary     string   `json:"summary,omitempty"`
	GeneratedAt string   `json:"generated_at,omitempty"`
	Checks      []Check  `json:"checks,omitempty"`
	Metrics     []Metric `json:"metrics,omitempty"`
}

// StatusPage answers with what current returns. An empty token means no token is needed.
func StatusPage(token string, current func() Status) http.HandlerFunc {
	want := sha256.Sum256([]byte("Bearer " + token))
	return func(w http.ResponseWriter, r *http.Request) {
		got := sha256.Sum256([]byte(r.Header.Get("Authorization")))
		if token != "" && subtle.ConstantTimeCompare(got[:], want[:]) != 1 {
			http.Error(w, "token needed", http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(current()) // always HTTP 200, also when the status is "down"
	}
}

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8090"
	}
	http.HandleFunc("/.well-known/homelab-status.json", StatusPage(os.Getenv("HOMELAB_STATUS_TOKEN"), func() Status {
		now := time.Now().UTC().Format(time.RFC3339)
		return Status{
			Contract: 1, ID: "my-project", Name: "My project", Status: "ok", Summary: "Everything is up to date", GeneratedAt: now,
			Checks:  []Check{{ID: "sync", Label: "Data updates", Status: "ok", Message: "Updated on time", CheckedAt: now}},
			Metrics: []Metric{{ID: "goroutines", Label: "Running goroutines", Value: float64(runtime.NumGoroutine())}},
		}
	}))
	if err := http.ListenAndServe("127.0.0.1:"+port, nil); err != nil {
		panic(err)
	}
}
