package battleauto

import (
	"image"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type probe struct {
	state        string
	field, bar   bool
	fields, bars int
}

func (p *probe) GetAnchor(string) (string, error)   { return p.state, nil }
func (p *probe) SetAnchor(_ string, v string) error { p.state = v; return nil }
func (p *probe) RunRecognition(name string, _ image.Image, _ ...any) (*maa.RecognitionDetail, error) {
	if name == ready {
		p.bars++
		return &maa.RecognitionDetail{Hit: p.bar}, nil
	}
	p.fields++
	return &maa.RecognitionDetail{Hit: p.field}, nil
}
func TestBattleLifetime(t *testing.T) {
	p := &probe{state: ready, bar: true}
	if on, valid := Check(p, nil, "field"); on || valid || p.bars != 0 {
		t.Fatal("non-combat frame latched")
	}
	p.field = true
	if on, valid := Check(p, nil, "field"); !on || !valid || p.state != confirmed {
		t.Fatal("missing confirmation")
	}
	p.bar = false
	for range 3 {
		if on, valid := Check(p, nil, "field"); !on || !valid || p.bars != 1 || p.fields != 2 {
			t.Fatal("re-entry inspected the image again")
		}
	}
	p.state = ready
	if on, valid := Check(p, nil, "field"); on || !valid || p.bars != 2 {
		t.Fatal("next battle retained the old confirmation")
	}
	p.state = ""
	if _, valid := Check(p, nil, "field"); valid {
		t.Fatal("missing task state allowed an input")
	}
}
