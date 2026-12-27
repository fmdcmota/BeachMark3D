partdown 3
assembly "Nested" {
  use unit = assembly("joints.asm")
  use cap = part("peg.part")
  joint cap_on = fixed(unit.c.tip, cap.foot, same_way: true)
  joint spin_cap = revolute(unit.pins[1].tip, cap.tip, follows: unit.turn, ratio: 2)
}
