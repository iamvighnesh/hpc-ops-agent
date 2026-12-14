// Package scenarios embeds the YAML files that drive the fake backend.
// The same files are read by agent-evals, so each one is a fixed,
// reviewable snapshot of a cluster.
package scenarios

import (
	"embed"
	"fmt"
	"io/fs"
	"sort"
	"strings"
)

//go:embed *.yaml
var files embed.FS

// Read returns the raw YAML of the named scenarion, for example, "default".
func Read(name string) ([]byte, error) {
	data, err := files.ReadFile(name + ".yaml")
	if err != nil {
		return nil, fmt.Errorf("Scenarion %q not found (available: %s)", name, strings.Join(Names(), ", "))
	}
	return data, nil
}

// Names lists every embedded scenarion, sorted
func Names() []string {
	matches, _ := fs.Glob(files, "*.yaml")
	names := make([]string, 0, len(matches))
	for _, match := range matches {
		names = append(names, strings.TrimSuffix(match, ".yaml"))
	}
	sort.Strings(names)
	return names
}
