@tool
extends Node3D
## One piece of the track. Its content runs from z = 0 (where it starts) to z = -length
## (forward is -Z). The track (track.gd) strings sections together and, for sections with spin on, turns each
## one by a random angle around the flight path, so lay those out with that in mind.
## The ship can fly anywhere within bound_radius of the centre line, and not below floor_y.

@export_enum("clouds", "islands", "canyon", "storm") var kind := "clouds"
@export var length := 120.0
@export var bound_radius := 40.0
## Turn the section by a random angle around the flight path (off for sections with a ground or a cloud sea)
@export var spin := false
## The ship can't fly lower than this (ground, clouds); -100 = nothing below
@export var floor_y := -14.0
## 0 = from the start, 1 = after a while, 2 = later still (see track.gd)
@export_range(0, 2) var difficulty := 0
