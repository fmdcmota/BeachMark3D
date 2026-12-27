partdown 2
assembly "Old" {
  use p = part("units2.part")
  joint j = revolute(world, p.end, same_way: true, at: 45)
}
