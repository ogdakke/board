import Spec.Progress.Examples
import Lean
open Lean Plasma.Delivery Plasma.Delivery.Examples Plasma.Progress

-- Independent Python reference consumes only the public scenario choices
-- and a projected trace of actual F6 steps, not this scheduler's branches.
def chosen (log : Log) (s : State) (tick : Nat) : State :=
  if !s.queue.isEmpty then (emitOne s current true).after
  else if s.scanned < log.length then (scanOne log s current).after
  else if s.issued < log.length then (checkpoint s current (200+tick) true).after
  else match s.checkpointToken with
       | none => s
       | some t => (acknowledge s t true).after

def project (s : State) : Json := Json.mkObj [
  ("scanned",toJson s.scanned),("issued",toJson s.issued),
  ("acknowledged",toJson s.acknowledged),("queue",toJson (s.queue.map (·.pos))),
  ("sent",toJson s.sent),("online",toJson s.online)]

def row (tag : Nat) : Event :=
  match tag with
  | 0 => visible1
  | 1 => hidden
  | _ => filtered

def main : IO Unit := do
  for a in [0:3] do
    for b in [0:3] do
      for c in [0:3] do
        let tags := [a,b,c]
        let log := tags.map row
        for cap in [0:3] do
          -- All 8 three-tick stutter masks, repeated cyclically. The all-idle
          -- history intentionally never delivers; zero capacity may stall.
          for mask in [0:8] do
            let mut s := init current cursor0 0 cap
            let mut trace := [project s]
            for tick in [0:30] do
              unless mask / (2^(tick%3)) % 2 == 1 do
                s := chosen log s tick
              trace := trace ++ [project s]
            IO.println (Json.mkObj [("tags",toJson tags),("capacity",toJson cap),
              ("stutterMask",toJson mask),("trace",toJson trace)]).compress
