partdown 3
assembly "New" {
  use p = part("units3.part")
  joint j = revolute(world, p.end, same_way: true, at: 45 deg)
}
