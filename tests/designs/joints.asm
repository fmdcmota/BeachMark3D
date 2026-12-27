partdown 3
assembly "Joint conventions" {
  param lift = 2 mm
  use block = part("block.part", w: 50 mm)
  use a = part("peg.part")
  use b = part("peg.part", d: 6 mm)
  use c = part("peg.part")
  use pins = part("peg.part", copies: 4, mirror: yz)
  use spare = part("peg.part", copies: 0)
  use wheel = part("wheel.part")

  joint seat = fixed(world, block.base, same_way: true)
  // Default same_way: the z axes oppose.
  joint hang = fixed(block.east, a.foot,
    offset_a: place(origin: [0, lift, 0], z: [0, 0, 1]),
    offset_b: place(origin: [0, 0, 1 mm], z: [0, 0, 1]))
  joint turn = revolute(block.base, b.foot, same_way: true, limit: -1..1 rad, at: 90 deg)
  joint travel = prismatic(b.tip, c.foot, same_way: true, follows: turn, per_turn: 12 mm)
  joint geared = revolute(block.lid, wheel.axle, same_way: true, follows: turn, ratio: -0.5)
  joint pegs = fixed(block.seats, pins.foot, same_way: true)
  joint parked = fixed(world, spare.foot)
  close loop = pin_slot(b.tip, c.tip, same_way: true)
  fit held = threaded(pins, block)
  joint broken = fixed(block.heads, c.tip)
  pose open = [turn: 10 deg]
  check no_collisions()
}
