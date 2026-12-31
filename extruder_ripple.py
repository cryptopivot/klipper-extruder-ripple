# Extruder ripple correction for Klipper: takes the "wood grain" out of the walls.
#
# A stepper motor does not turn perfectly evenly. Its small error repeats with
# every electrical turn of the driver (4 full steps), so an extruder feeds a
# little too much and a little too little, over and over, and that shows on the
# wall as slanted dashes. This module bends the extruder's position by the exact
# opposite, after pressure advance, tied to the driver's true angle.
#
# Copyright (C) 2026  Field Pivot
# Built by Field Pivot with help from our AI crew.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import hashlib, logging, math, os, subprocess
import cffi
import chelper

MAX_HARMONIC = 4
MAX_PERCENT = 30.       # all harmonics together: the feed never goes backwards
FADE_CYCLES = 2.        # every change comes in softly, over this many repeats
TMC_DRIVERS = ["tmc2130", "tmc2208", "tmc2209", "tmc2240", "tmc2660", "tmc5160"]

C_SOURCE = r"""
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "compiler.h"
#include "itersolve.h"

#define MAX_STEPPERS 8
#define MAX_H 4

struct ripple {
    struct stepper_kinematics *sk;
    sk_calc_callback orig_cb;
    double inv_cycle, fade_start, inv_fade;
    int n;
    double s0[MAX_H], c0[MAX_H], s1[MAX_H], c1[MAX_H];
};
static struct ripple ripples[MAX_STEPPERS];

static inline struct ripple *
find_ripple(struct stepper_kinematics *sk)
{
    int i;
    for (i = 0; i < MAX_STEPPERS; i++)
        if (ripples[i].sk == sk)
            return &ripples[i];
    return NULL;
}

// For calls from outside: never hand out a free place
static struct ripple *
lookup_ripple(uintptr_t skp)
{
    return skp ? find_ripple((void*)skp) : NULL;
}

static inline double
fade_at(struct ripple *r, double pos)
{
    double u = (pos - r->fade_start) * r->inv_fade;
    return u <= 0. ? 0. : (u >= 1. ? 1. : u);
}

// How far the motor has to be ahead (+) or behind (-) at this position
static double
correction(struct ripple *r, double pos)
{
    if (!r->n)
        return 0.;
    double turns = pos * r->inv_cycle, u = fade_at(r, pos), res = 0.;
    double a = 2. * M_PI * (turns - floor(turns));
    double s = sin(a), c = cos(a), sh = s, ch = c;
    int i;
    for (i = 0; ; ) {
        res += ((r->s0[i] + u * (r->s1[i] - r->s0[i])) * sh
                + (r->c0[i] + u * (r->c1[i] - r->c0[i])) * ch);
        if (++i >= r->n)
            return res;
        double ns = sh * c + ch * s;
        ch = ch * c - sh * s;
        sh = ns;
    }
}

static double
ripple_calc_position(struct stepper_kinematics *sk, struct move *m
                     , double move_time)
{
    struct ripple *r = find_ripple(sk);
    double pos = r->orig_cb(sk, m, move_time);
    return pos + correction(r, pos);
}

int __visible
ripple_attach(uintptr_t skp)
{
    struct stepper_kinematics *sk = (void*)skp;
    if (!sk)
        return -3;
    struct ripple *r = find_ripple(sk);
    if (!r)
        r = find_ripple(NULL);
    if (!r)
        return -1;
    // A stale entry of a stepper that is gone is simply taken over
    if (sk->calc_position_cb == ripple_calc_position)
        return -2;
    memset(r, 0, sizeof(*r));
    r->orig_cb = sk->calc_position_cb;
    r->sk = sk;
    sk->calc_position_cb = ripple_calc_position;
    return 0;
}

void __visible
ripple_detach(uintptr_t skp)
{
    struct stepper_kinematics *sk = (void*)skp;
    struct ripple *r = lookup_ripple(skp);
    if (!r)
        return;
    if (sk->calc_position_cb == ripple_calc_position)
        sk->calc_position_cb = r->orig_cb;
    memset(r, 0, sizeof(*r));
}

// The plain position that belongs to the motor's last step
static double
plain_position(struct ripple *r)
{
    double cpos = r->sk->commanded_pos, pos = cpos;
    int i;
    for (i = 0; i < 12; i++)
        pos = cpos - correction(r, pos);
    return pos;
}

// Go softly from the correction in use now to a new one, starting at the
// motor's last step.  Nothing jumps, even if the scale (cycle) changes.
void __visible
ripple_set(uintptr_t skp, double cycle, double fade, double *s, double *c)
{
    struct ripple *r = lookup_ripple(skp);
    if (!r)
        return;
    double pos = plain_position(r), u = fade_at(r, pos);
    double shift = 2. * M_PI * fmod(pos * r->inv_cycle - pos / cycle, 1.);
    int i, n = 0;
    for (i = 0; i < MAX_H; i++) {
        double cs = r->s0[i] + u * (r->s1[i] - r->s0[i]);
        double cc = r->c0[i] + u * (r->c1[i] - r->c0[i]);
        double sd = sin((i + 1) * shift), cd = cos((i + 1) * shift);
        r->s0[i] = cs * cd - cc * sd;
        r->c0[i] = cs * sd + cc * cd;
        r->s1[i] = s[i];
        r->c1[i] = c[i];
        if (r->s0[i] || r->c0[i] || s[i] || c[i])
            n = i + 1;
    }
    r->inv_cycle = 1. / cycle;
    r->fade_start = pos;
    r->inv_fade = 1. / fade;
    r->n = n;
}

double __visible
ripple_get_correction(uintptr_t skp)
{
    struct ripple *r = lookup_ripple(skp);
    return r ? correction(r, plain_position(r)) : 0.;
}
"""

C_DEFS = """
    int ripple_attach(uintptr_t skp);
    void ripple_detach(uintptr_t skp);
    void ripple_set(uintptr_t skp, double cycle, double fade
        , double *s, double *c);
    double ripple_get_correction(uintptr_t skp);
"""

# The C part is built once against the headers of the Klipper that runs it, and
# again by itself if those headers change
def load_c_part():
    cdir = os.path.dirname(os.path.realpath(chelper.__file__))
    tag = hashlib.sha256(C_SOURCE.encode())
    for name in ("itersolve.h", "compiler.h"):
        with open(os.path.join(cdir, name), 'rb') as f:
            tag.update(f.read())
    mydir = os.path.dirname(os.path.realpath(__file__))
    base = os.path.join(mydir, "extruder_ripple_" + tag.hexdigest()[:12])
    if not os.path.exists(base + ".so"):
        tmp = "%s.%d.tmp" % (base, os.getpid())
        cmd = ["gcc", "-Wall", "-O2", "-shared", "-fPIC", "-I", cdir,
               "-x", "c", "-", "-o", tmp, "-lm"]
        res = subprocess.run(cmd, input=C_SOURCE.encode(), timeout=60,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if res.returncode:
            raise Exception("gcc: " + res.stdout.decode(errors='replace'))
        os.rename(tmp, base + ".so")
    ffi = cffi.FFI()
    ffi.cdef(C_DEFS)
    return ffi, ffi.dlopen(base + ".so")

class ExtruderRipple:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.stepper_name = config.get('stepper', 'extruder')
        self.enabled = config.getboolean('enabled', True)
        self.waves = {}
        for h in range(1, MAX_HARMONIC + 1):
            suffix = "" if h == 1 else "_%d" % (h,)
            self.waves[h] = (
                config.getfloat('percent' + suffix, 0., minval=0.,
                                maxval=MAX_PERCENT),
                config.getfloat('degrees' + suffix, 0.))
        if sum([p for p, d in self.waves.values()]) > MAX_PERCENT:
            raise config.error("extruder_ripple: more than %d percent together"
                               % (MAX_PERCENT,))
        self.ffi = self.lib = self.stepper = self.tmc = self.skp = None
        self.problem = "not connected yet"
        self.want = self._target()
        self.pending = []
        self.last_key = None
        self.is_active = False
        self.section_name = config.get_name()
        self.printer.register_event_handler("klippy:connect",
                                            self._hide_section)
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        self.printer.register_event_handler("klippy:disconnect",
                                            self._handle_disconnect)
        gcode = self.printer.lookup_object('gcode')
        gcode.register_mux_command("EXTRUDER_RIPPLE", "STEPPER",
                                   self.stepper_name, self.cmd_EXTRUDER_RIPPLE,
                                   desc=self.cmd_EXTRUDER_RIPPLE_help)
        if self.stepper_name == 'extruder':
            gcode.register_mux_command("EXTRUDER_RIPPLE", "STEPPER", None,
                                       self.cmd_EXTRUDER_RIPPLE,
                                       desc=self.cmd_EXTRUDER_RIPPLE_help)
    # KlipperScreen takes every config section whose name starts with
    # "extruder" for an extruder, and would show a second one (T1) for this
    # one.  So it is left out of the config that Klipper shows to screens
    def _hide_section(self):
        try:
            configfile = self.printer.lookup_object('configfile')
            configfile.status_raw_config.pop(self.section_name, None)
        except Exception:
            logging.exception("extruder_ripple: could not hide the section")
    def _target(self):
        if not self.enabled:
            return ()
        return tuple([(h, p, d) for h, (p, d) in sorted(self.waves.items())
                      if p])
    # Whatever goes wrong here only leaves the correction off: the printer
    # itself must keep working
    def _handle_connect(self):
        try:
            self._connect()
            self.problem = None
        except Exception as e:
            self.problem = str(e).strip()
            logging.exception("extruder_ripple stays off: %s", self.problem)
    def _connect(self):
        extruder = self.printer.lookup_object(self.stepper_name)
        self.stepper = extruder.extruder_stepper.stepper
        for driver in TMC_DRIVERS:
            tmc = self.printer.lookup_object(
                "%s %s" % (driver, self.stepper_name), None)
            if tmc is not None:
                self.tmc = tmc
        if self.tmc is None:
            raise Exception("no TMC driver found for " + self.stepper_name)
        self.ffi, self.lib = load_c_part()
        motion_queuing = self.printer.lookup_object('motion_queuing')
        ffi_main, ffi_lib = chelper.get_ffi()
        sk = self.stepper.get_stepper_kinematics()
        self.sk = sk        # keeps it alive as long as this object
        skp = int(ffi_main.cast("uintptr_t", sk))
        ret = self.lib.ripple_attach(skp)
        if ret:
            raise Exception("could not attach (%d)" % (ret,))
        self.skp = skp
        motion_queuing.register_flush_callback(self._handle_flush)
    def _handle_disconnect(self):
        if self.skp is not None:
            self.lib.ripple_detach(self.skp)
            self.skp = None
    # Runs right before each batch of steps is made.  The motor's zero can
    # change (driver reset, new rotation distance), so it is looked at each time
    def _handle_flush(self, flush_time, step_gen_time):
        if self.skp is None:
            return
        while self.pending and self.pending[0][0] <= step_gen_time:
            self.want = self.pending.pop(0)[1]
        offset, phases = self.tmc.get_phase_offset()
        step_dist = self.stepper.get_step_dist()
        zero = -self.stepper.mcu_to_commanded_position(0)
        key = (self.want, offset, phases, step_dist, zero)
        if key != self.last_key:
            self.last_key = key
            self._apply(*key)
    def _apply(self, want, offset, phases, step_dist, zero):
        cycle = phases * step_dist
        s, c = [0.] * MAX_HARMONIC, [0.] * MAX_HARMONIC
        self.is_active = bool(want) and offset is not None
        if self.is_active:
            # The driver's angle at position 0
            angle = 2. * math.pi * (math.fmod(zero / step_dist, phases)
                                    + offset) / phases
            for h, percent, degrees in want:
                size = percent / 100. * cycle / (2. * math.pi * h)
                a = h * angle + math.radians(degrees)
                s[h-1], c[h-1] = size * math.cos(a), size * math.sin(a)
        self.lib.ripple_set(self.skp, cycle, FADE_CYCLES * cycle, s, c)
    def get_status(self, eventtime):
        res = {'enabled': self.enabled, 'active': self.is_active,
               'problem': self.problem}
        for h, (percent, degrees) in self.waves.items():
            suffix = "" if h == 1 else "_%d" % (h,)
            res['percent' + suffix] = percent
            res['degrees' + suffix] = degrees
        return res
    cmd_EXTRUDER_RIPPLE_help = "Set or show the extruder's ripple correction"
    def cmd_EXTRUDER_RIPPLE(self, gcmd):
        waves = dict(self.waves)
        for h in waves:
            suffix = "" if h == 1 else "_%d" % (h,)
            waves[h] = (gcmd.get_float('PERCENT' + suffix, waves[h][0],
                                       minval=0., maxval=MAX_PERCENT),
                        gcmd.get_float('DEGREES' + suffix, waves[h][1]))
        if sum([p for p, d in waves.values()]) > MAX_PERCENT:
            raise gcmd.error("More than %d percent together" % (MAX_PERCENT,))
        enabled = bool(gcmd.get_int('ENABLE', self.enabled, minval=0, maxval=1))
        if waves != self.waves or enabled != self.enabled:
            self.waves, self.enabled = waves, enabled
            if self.skp is not None:
                # Takes effect at this place in the print, the head never stops
                want = self._target()
                toolhead = self.printer.lookup_object('toolhead')
                toolhead.register_lookahead_callback(
                    lambda print_time: self.pending.append((print_time, want)))
        if self.problem is not None:
            gcmd.respond_info("extruder_ripple is off: " + self.problem)
            return
        info = ", ".join(["%d per turn: %.2f%% at %.1f degrees" % (h, p, d)
                          for h, (p, d) in sorted(waves.items()) if p])
        gcmd.respond_info("extruder_ripple %s: %s" % (
            "on" if enabled else "off", info or "nothing set"))

def load_config(config):
    return ExtruderRipple(config)

def load_config_prefix(config):
    return ExtruderRipple(config)
