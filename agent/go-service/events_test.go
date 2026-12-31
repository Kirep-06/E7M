package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// Keep the opt-in contract verifiable even when building with the stock SDK.
func TestEmptyNodeEventOptIns(t *testing.T) {
	for path, receiver := range map[string]string{
		"episode/motion.go":              "storyMotion",
		"exploration/round.go":           "target",
		"pkg/recogtarget/round.go":       "roundSink",
		"taskersink/userlog/register.go": "sink",
	} {
		file, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		want := map[string]bool{"E7MSkipEmptyNodeEvents": true, "OnNodeRecognition": true, "OnNodeRecognitionNode": true, "OnNodeActionNode": true}
		for _, decl := range file.Decls {
			fn, ok := decl.(*ast.FuncDecl)
			if !ok || fn.Recv == nil || !want[fn.Name.Name] {
				continue
			}
			ptr, ok := fn.Recv.List[0].Type.(*ast.StarExpr)
			if !ok {
				continue
			}
			id, ok := ptr.X.(*ast.Ident)
			if !ok || id.Name != receiver {
				continue
			}
			if fn.Body == nil || len(fn.Body.List) != 0 {
				t.Errorf("%s: remove opt-in before handling %s", path, fn.Name)
			}
			delete(want, fn.Name.Name)
		}
		if len(want) > 0 {
			t.Errorf("%s: missing contract methods %v", path, want)
		}
	}
}
