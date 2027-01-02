// Made by tools/effects_unity.mjs from format.mjs of the Studio. Do not edit: change format.mjs and make it anew.
namespace BuildBible.Effects.Editor
{
    /// <summary>The limits of the format as the Studio keeps them.</summary>
    internal static class EffectLimits
    {
        public const string Text = @"{
 ""limits"": {
  ""layers"": 1000,
  ""instances"": 1000000,
  ""duration"": [
   0.05,
   120
  ],
  ""span"": 0.001
 },
 ""numbers"": {
  ""start"": [
   0,
   null
  ],
  ""end"": [
   0,
   null
  ],
  ""xStart"": [
   null,
   null
  ],
  ""xEnd"": [
   null,
   null
  ],
  ""yStart"": [
   null,
   null
  ],
  ""yEnd"": [
   null,
   null
  ],
  ""scaleStart"": [
   0,
   null
  ],
  ""scaleEnd"": [
   0,
   null
  ],
  ""rotationStart"": [
   null,
   null
  ],
  ""rotationEnd"": [
   null,
   null
  ],
  ""opacityStart"": [
   0,
   1
  ],
  ""opacityEnd"": [
   0,
   1
  ],
  ""fadeIn"": [
   0,
   null
  ],
  ""fadeOut"": [
   0,
   null
  ],
  ""tiltX"": [
   null,
   null
  ],
  ""tiltY"": [
   null,
   null
  ],
  ""z"": [
   null,
   null
  ],
  ""orbitCount"": [
   1,
   32
  ],
  ""orbitRadius"": [
   0.0001,
   20
  ],
  ""orbitSize"": [
   0.0001,
   5
  ],
  ""particleCount"": [
   1,
   200000
  ],
  ""particleLife"": [
   0.05,
   30
  ],
  ""emissionDuration"": [
   0,
   120
  ],
  ""emitterRadius"": [
   0,
   2
  ],
  ""particleSpeed"": [
   0,
   10
  ],
  ""particleSpread"": [
   0,
   180
  ],
  ""gravity"": [
   0,
   20
  ],
  ""drag"": [
   0,
   10
  ],
  ""particleSize"": [
   0.01,
   3
  ],
  ""sizeEnd"": [
   0,
   3
  ],
  ""seed"": [
   0,
   100000
  ],
  ""spin"": [
   -1080,
   1080
  ],
  ""strength"": [
   0.1,
   3
  ],
  ""trailWidth"": [
   0.01,
   3
  ],
  ""trailLength"": [
   0.02,
   2
  ],
  ""trailCurve"": [
   -5,
   5
  ],
  ""surfaceRadius"": [
   0.01,
   5
  ],
  ""surfaceRoughness"": [
   0,
   1
  ],
  ""surfaceGrowth"": [
   0.01,
   2
  ]
 },
 ""whole"": [
  ""orbitCount"",
  ""particleCount"",
  ""seed"",
  ""spin"",
  ""particleSpread""
 ],
 ""choices"": {
  ""renderMode"": [
   ""billboard"",
   ""plane3d"",
   ""orbit3d"",
   ""burst3d"",
   ""mesh3d"",
   ""trail3d"",
   ""surface3d"",
   ""symbol3d""
  ],
  ""easing"": [
   ""linear"",
   ""smooth"",
   ""easeOut"",
   ""outBack""
  ],
  ""trailPath"": [
   ""arc"",
   ""sweep"",
   ""spiral"",
   ""lightning""
  ],
  ""blend"": [
   ""normal"",
   ""additive""
  ],
  ""aspectMode"": [
   ""native"",
   ""square""
  ],
  ""meshShape"": [
   ""chip"",
   ""droplet"",
   ""shard"",
   ""splinter"",
   ""rind"",
   ""crumb"",
   ""leaf"",
   ""fiber"",
   ""mist"",
   ""tube"",
   ""funnel"",
   ""dome"",
   ""globe"",
   ""ground"",
   ""crescent"",
   ""helix"",
   ""surge"",
   ""hoop""
  ],
  ""burstShape"": [
   ""soft"",
   ""puff"",
   ""ring"",
   ""streak"",
   ""bolt"",
   ""glow"",
   ""light"",
   ""spark"",
   ""mote"",
   ""glint"",
   ""smoke"",
   ""toon"",
   ""flame"",
   ""bubble"",
   ""petal"",
   ""star"",
   ""shock"",
   ""swirl"",
   ""funnel"",
   ""hole"",
   ""rune"",
   ""hex"",
   ""crystal"",
   ""snow"",
   ""leaf"",
   ""feather"",
   ""moth"",
   ""slash"",
   ""beam"",
   ""crack"",
   ""veil"",
   ""wave"",
   ""pixel"",
   ""plus"",
   ""blast"",
   ""comet"",
   ""clash"",
   ""star5""
  ]
 },
 ""flow"": {
  ""limit"": 64,
  ""signals"": [
   ""curve"",
   ""wave"",
   ""kick"",
   ""flicker"",
   ""window"",
   ""touch"",
   ""bell"",
   ""spring""
  ],
  ""params"": {
   ""shape"": {
    ""form"": {
     ""of"": [
      ""ring"",
      ""disc"",
      ""sphere"",
      ""ball"",
      ""line"",
      ""box"",
      ""dome"",
      ""helix"",
      ""wings"",
      ""gauss"",
      ""sunflower"",
      ""knot"",
      ""heart""
     ]
    },
    ""size"": [
     0,
     6,
     0.8
    ],
    ""out"": [
     -12,
     12,
     1
    ],
    ""around"": [
     -12,
     12,
     0
    ],
    ""even"": [
     0,
     1,
     0
    ]
   },
   ""waves"": {
    ""count"": [
     1,
     12,
     3
    ],
    ""pause"": [
     0,
     3,
     0.2
    ]
   },
   ""born"": {
    ""layer"": {
     ""layer"": true
    },
    ""when"": {
     ""of"": [
      ""death"",
      ""hit"",
      ""along""
     ]
    },
    ""carry"": [
     0,
     1,
     0.2
    ]
   },
   ""throw"": {
    ""x"": [
     -20,
     20,
     3
    ],
    ""y"": [
     -20,
     20,
     0
    ],
    ""z"": [
     -20,
     20,
     0
    ]
   },
   ""curl"": {
    ""power"": [
     0,
     30,
     4
    ],
    ""scale"": [
     0.1,
     8,
     1.2
    ],
    ""flow"": [
     0,
     6,
     0.5
    ]
   },
   ""attract"": {
    ""x"": [
     -12,
     12,
     0
    ],
    ""y"": [
     -8,
     8,
     0
    ],
    ""z"": [
     -12,
     12,
     0
    ],
    ""power"": [
     -60,
     60,
     10
    ],
    ""near"": [
     0,
     4,
     0.3
    ]
   },
   ""orbit"": {
    ""axis"": {
     ""of"": [
      ""y"",
      ""z""
     ]
    },
    ""speed"": [
     -20,
     20,
     3,
     -80,
     80
    ],
    ""pull"": [
     -20,
     20,
     4,
     -320,
     320
    ],
    ""lift"": [
     -12,
     12,
     0,
     -190,
     190
    ]
   },
   ""chaos"": {
    ""kind"": {
     ""of"": [
      ""lorenz"",
      ""aizawa"",
      ""thomas"",
      ""halvorsen""
     ]
    },
    ""size"": [
     0.1,
     6,
     1
    ],
    ""speed"": [
     0,
     6,
     1
    ]
   },
   ""brake"": {
    ""power"": [
     0,
     20,
     3
    ]
   },
   ""ramp"": {
    ""a"": ""#fff6d0"",
    ""b"": ""#ffc24a"",
    ""c"": ""#ff6a2a"",
    ""d"": ""#4a1d14""
   },
   ""glow"": {
    ""power"": [
     0,
     8,
     1.6
    ],
    ""halo"": [
     0,
     1,
     0.5
    ]
   },
   ""lamp"": {
    ""color"": ""#ff9a3c"",
    ""power"": [
     0,
     20,
     1.5
    ],
    ""reach"": [
     0.2,
     40,
     5
    ]
   },
   ""stretch"": {
    ""amount"": [
     0,
     3,
     0.4
    ],
    ""most"": [
     1,
     40,
     10
    ],
    ""always"": [
     0,
     40,
     0
    ]
   },
   ""pop"": {
    ""power"": [
     0,
     2,
     0.6
    ],
    ""speed"": [
     1,
     14,
     5
    ]
   },
   ""erode"": {
    ""grain"": [
     0.5,
     10,
     2.4
    ],
    ""soft"": [
     0.01,
     1,
     0.12
    ]
   },
   ""ink"": {
    ""width"": [
     0,
     0.5,
     0.09
    ],
    ""color"": ""#2b1d18"",
    ""shade"": [
     0,
     1,
     0.3
    ]
   },
   ""tail"": {
    ""time"": [
     0.02,
     2,
     0.25
    ],
    ""width"": [
     0.02,
     3,
     0.5
    ]
   },
   ""web"": {
    ""reach"": [
     0.05,
     4,
     0.7
    ],
    ""width"": [
     0.002,
     0.3,
     0.03
    ],
    ""bright"": [
     0,
     1,
     0.7
    ]
   },
   ""bolt"": {
    ""to"": {
     ""of"": [
      ""point"",
      ""middle"",
      ""next"",
      ""near"",
      ""axis""
     ]
    },
    ""x"": [
     -12,
     12,
     0
    ],
    ""y"": [
     -8,
     8,
     -3
    ],
    ""z"": [
     -12,
     12,
     0
    ],
    ""jag"": [
     0,
     2,
     0.5
    ],
    ""forks"": [
     0,
     8,
     3
    ],
    ""width"": [
     0.005,
     0.6,
     0.06
    ],
    ""rate"": [
     1,
     60,
     18
    ]
   },
   ""flat"": {
    ""x"": [
     -90,
     90,
     -72
    ],
    ""y"": [
     -90,
     90,
     0
    ]
   },
   ""face"": {
    ""by"": {
     ""of"": [
      ""out"",
      ""way"",
      ""top""
     ]
    },
    ""how"": {
     ""of"": [
      ""tip"",
      ""plate""
     ]
    },
    ""rise"": [
     0,
     1,
     0
    ],
    ""roll"": [
     -180,
     180,
     0
    ]
   },
   ""stream"": {
    ""kind"": {
     ""of"": [
      ""streaks"",
      ""tongues"",
      ""veins"",
      ""billows"",
      ""bands"",
      ""hexes"",
      ""ridges"",
      ""marble"",
      ""caustics"",
      ""maze""
     ]
    },
    ""scale"": [
     0.3,
     12,
     3
    ],
    ""flow"": [
     -8,
     8,
     1.5
    ],
    ""swirl"": [
     -4,
     4,
     0.4
    ],
    ""cut"": [
     0,
     1,
     0.45
    ],
    ""soft"": [
     0.01,
     1,
     0.18
    ],
    ""fade"": [
     0,
     1,
     0.35
    ],
    ""rim"": [
     -1,
     2,
     -0.5
    ],
    ""relief"": [
     0,
     1,
     0
    ]
   },
   ""tinge"": {
    ""a"": ""#0d0318"",
    ""b"": ""#3f0f66"",
    ""c"": ""#9b2fe0"",
    ""d"": ""#f0b8ff"",
    ""power"": [
     0,
     1,
     0.8
    ],
    ""lift"": [
     -1,
     1,
     0
    ],
    ""shine"": [
     0,
     3,
     0.3
    ]
   },
   ""flare"": {
    ""color"": ""#cfe0ff"",
    ""power"": [
     0,
     8,
     2.5
    ],
    ""rate"": [
     0.5,
     20,
     5
    ],
    ""size"": [
     0.2,
     4,
     1
    ]
   },
   ""bend"": {
    ""kind"": {
     ""of"": [
      ""heat"",
      ""lens"",
      ""wave"",
      ""twist""
     ]
    },
    ""power"": [
     -4,
     4,
     1
    ],
    ""size"": [
     0.3,
     6,
     1.5
    ],
    ""scale"": [
     0.3,
     8,
     1.6
    ],
    ""flow"": [
     -8,
     8,
     2
    ],
    ""body"": [
     0,
     1,
     1
    ]
   },
   ""warp"": {
    ""power"": [
     0,
     2,
     0.35
    ],
    ""scale"": [
     0.3,
     8,
     2
    ],
    ""flow"": [
     -8,
     8,
     1.5
    ]
   },
   ""twist"": {
    ""turns"": [
     -3,
     3,
     0.6
    ],
    ""spin"": [
     -8,
     8,
     0
    ]
   },
   ""repeat"": {
    ""count"": [
     2,
     16,
     6
    ],
    ""radius"": [
     0,
     0.9,
     0.45
    ],
    ""size"": [
     0.1,
     1,
     0.5
    ],
    ""turn"": [
     -180,
     180,
     0
    ]
   },
   ""texture"": {
    ""kind"": {
     ""of"": [
      ""clouds"",
      ""streaks"",
      ""cells"",
      ""scales"",
      ""ridges"",
      ""marble"",
      ""caustics"",
      ""maze""
     ]
    },
    ""power"": [
     0,
     1,
     0.7
    ],
    ""scale"": [
     0.3,
     12,
     3
    ],
    ""flow"": [
     -8,
     8,
     1
    ]
   },
   ""mask"": {
    ""form"": {
     ""of"": [
      ""round"",
      ""up"",
      ""side"",
      ""arc""
     ]
    },
    ""from"": [
     0,
     1,
     0
    ],
    ""to"": [
     0,
     1,
     1
    ],
    ""soft"": [
     0,
     1,
     0.15
    ]
   },
   ""tones"": {
    ""count"": [
     2,
     8,
     3
    ],
    ""soft"": [
     0,
     1,
     0.08
    ]
   },
   ""hue"": {
    ""turn"": [
     -180,
     180,
     60
    ],
    ""rich"": [
     0,
     3,
     1
    ],
    ""bright"": [
     0,
     3,
     1
    ]
   },
   ""heat"": {
    ""a"": ""#5a0f06"",
    ""b"": ""#f0500f"",
    ""c"": ""#ffc23c"",
    ""d"": ""#fff6d8"",
    ""lift"": [
     -1,
     1,
     0
    ],
    ""cool"": [
     -1,
     2,
     0
    ]
   },
   ""sheet"": {
    ""take"": {
     ""of"": [
      ""life"",
      ""loop"",
      ""own""
     ]
    },
    ""columns"": [
     1,
     16,
     4
    ],
    ""rows"": [
     1,
     16,
     2
    ],
    ""count"": [
     1,
     256,
     8
    ],
    ""smooth"": [
     0,
     1,
     1
    ],
    ""times"": [
     0.1,
     40,
     1
    ],
    ""lift"": [
     -1,
     1,
     0
    ]
   },
   ""frames"": {
    ""rate"": [
     4,
     30,
     12
    ]
   },
   ""kick"": {
    ""peak"": [
     0.005,
     0.9,
     0.1
    ],
    ""fall"": [
     0.2,
     12,
     3
    ]
   },
   ""flicker"": {
    ""speed"": [
     0.5,
     40,
     9
    ],
    ""depth"": [
     0,
     1,
     0.7
    ]
   },
   ""touch"": {
    ""soft"": [
     0,
     3,
     0.05
    ]
   },
   ""window"": {
    ""from"": [
     0,
     1,
     0.15
    ],
    ""to"": [
     0,
     1,
     0.75
    ],
    ""edge"": [
     0,
     1,
     0.12
    ]
   },
   ""wind"": {
    ""x"": [
     -20,
     20,
     2
    ],
    ""y"": [
     -20,
     20,
     0
    ],
    ""z"": [
     -20,
     20,
     0
    ]
   },
   ""gravity"": {
    ""g"": [
     -20,
     20,
     4
    ]
   },
   ""turbulence"": {
    ""power"": [
     0,
     20,
     3
    ],
    ""frequency"": [
     0.1,
     12,
     2
    ]
   },
   ""vortex"": {
    ""speed"": [
     -15,
     15,
     2
    ]
   },
   ""floor"": {
    ""level"": [
     -10,
     10,
     -1
    ],
    ""bounce"": [
     0,
     1,
     0.65
    ],
    ""friction"": [
     0,
     1,
     0.15
    ]
   },
   ""block"": {
    ""form"": {
     ""of"": [
      ""plane"",
      ""ball"",
      ""pillar"",
      ""box""
     ]
    },
    ""side"": {
     ""of"": [
      ""out"",
      ""in""
     ]
    },
    ""x"": [
     -20,
     20,
     0
    ],
    ""y"": [
     -20,
     20,
     -1
    ],
    ""z"": [
     -20,
     20,
     0
    ],
    ""size"": [
     0.05,
     20,
     2
    ],
    ""tall"": [
     0.05,
     20,
     2
    ],
    ""turn"": [
     -180,
     180,
     0
    ],
    ""lean"": [
     -90,
     90,
     0
    ],
    ""bounce"": [
     0,
     1,
     0.4
    ],
    ""friction"": [
     0,
     1,
     0.3
    ],
    ""gap"": [
     0,
     2,
     0
    ]
   },
   ""size"": {
    ""start"": [
     0,
     4,
     0.5
    ],
    ""end"": [
     0,
     4,
     1.8
    ]
   },
   ""color"": {
    ""start"": ""#ffca42"",
    ""end"": ""#ff5020""
   },
   ""opacity"": {
    ""start"": [
     0,
     1,
     1
    ],
    ""end"": [
     0,
     1,
     0
    ]
   },
   ""curve"": {
    ""start"": [
     0,
     1,
     0
    ],
    ""mid"": [
     0,
     1,
     1
    ],
    ""end"": [
     0,
     1,
     0
    ]
   },
   ""wave"": {
    ""frequency"": [
     0.1,
     12,
     2
    ],
    ""phase"": [
     0,
     1,
     0
    ]
   },
   ""bell"": {
    ""peak"": [
     0,
     1,
     0.5
    ],
    ""width"": [
     0.02,
     1,
     0.18
    ]
   },
   ""spring"": {
    ""times"": [
     0.5,
     12,
     3
    ],
    ""fall"": [
     0.5,
     12,
     4
    ]
   }
  }
 },
 ""keys"": {
  ""most"": 400,
  ""eases"": [
   ""smooth"",
   ""linear"",
   ""in"",
   ""out"",
   ""back"",
   ""bounce"",
   ""spring"",
   ""hold""
  ],
  ""layer"": {
   ""x"": [
    -8,
    8,
    0.01,
    0,
    -1000,
    1000
   ],
   ""y"": [
    -4.5,
    4.5,
    0.01,
    0,
    -1000,
    1000
   ],
   ""z"": [
    -8,
    8,
    0.01,
    0,
    -1000,
    1000
   ],
   ""scale"": [
    0,
    5,
    0.01,
    1,
    0,
    100
   ],
   ""wide"": [
    0,
    3,
    0.01,
    1,
    0,
    20
   ],
   ""tall"": [
    0,
    3,
    0.01,
    1,
    0,
    20
   ],
   ""turn"": [
    -360,
    360,
    1,
    0,
    -36000,
    36000
   ],
   ""seen"": [
    0,
    1,
    0.01,
    1,
    0,
    1
   ]
  }
 },
 ""without"": [
  ""tail"",
  ""web"",
  ""bolt""
 ],
 ""lined"": 2000
}";
    }
}
