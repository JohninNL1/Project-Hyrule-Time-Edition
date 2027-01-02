// SPDX-License-Identifier: GPL-3.0-or-later
// The PS VR2, first person: of Link only his hands, his forearms and what he holds are drawn (tests/test_headset_arms.py), with the Sense controllers where
// the player's own hands are. The renderer gives the graphics chip other bone matrices for the scene's picture; his shadow and the game's own
// rules keep the game's. All else of him is left out: it is elsewhere than the player's body, and seen from his own eyes it would hang in the picture.
//
// The arms (the grip laid on his hand, the elbow, the fingers, the shoulders under the head) are after OcarinaVR's rt_hands.cpp
// (GPL-3.0-or-later, the ReTraced project). What he holds is known by the game's own models, after LongshotVR's held_gear.inc (GPL-3.0). The
// skeleton and the lists are in hyrule_arms.bin, which the builder makes from the player's own game (nx2/link_arms.py).
#pragma once
#include "headset.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace headset {
namespace arms {
struct V3 { double x = 0, y = 0, z = 0; };
inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V3 operator*(V3 a, double k) { return {a.x * k, a.y * k, a.z * k}; }
inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline double len(V3 a) { return std::sqrt(dot(a, a)); }
inline V3 unit(V3 a, V3 otherwise = {0, 1, 0}) { const double n = len(a); return n > 1e-9 ? a * (1 / n) : otherwise; }
/// A turn and a size (rows), and a place
struct X { double r[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}}; V3 t; };
inline V3 turned(const X& a, V3 v) {
    return {a.r[0][0] * v.x + a.r[0][1] * v.y + a.r[0][2] * v.z, a.r[1][0] * v.x + a.r[1][1] * v.y + a.r[1][2] * v.z, a.r[2][0] * v.x + a.r[2][1] * v.y + a.r[2][2] * v.z};
}
inline X mul(const X& a, const X& b) {
    X o;
    for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) o.r[i][j] = a.r[i][0] * b.r[0][j] + a.r[i][1] * b.r[1][j] + a.r[i][2] * b.r[2][j];
    o.t = turned(a, b.t) + a.t;
    return o;
}
/// Its turn alone, the other way round
inline X back(const X& a) { X o; for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) o.r[i][j] = a.r[j][i]; return o; }
inline X turn_of(const X& a) { X o = a; o.t = {}; return o; }
inline X scaled(X a, double k) { for (auto& row : a.r) for (double& v : row) v *= k; return a; }
inline X columns(V3 a, V3 b, V3 c) { return {{{a.x, b.x, c.x}, {a.y, b.y, c.y}, {a.z, b.z, c.z}}, {}}; }
inline X inverse(const X& a) {
    const auto& m = a.r;
    const double c0 = m[1][1] * m[2][2] - m[1][2] * m[2][1], c1 = m[1][0] * m[2][2] - m[1][2] * m[2][0], c2 = m[1][0] * m[2][1] - m[1][1] * m[2][0];
    const double det = m[0][0] * c0 - m[0][1] * c1 + m[0][2] * c2, d = std::fabs(det) > 1e-12 ? 1 / det : 0;
    X o{{{c0 * d, (m[0][2] * m[2][1] - m[0][1] * m[2][2]) * d, (m[0][1] * m[1][2] - m[0][2] * m[1][1]) * d},
         {-c1 * d, (m[0][0] * m[2][2] - m[0][2] * m[2][0]) * d, (m[0][2] * m[1][0] - m[0][0] * m[1][2]) * d},
         {c2 * d, (m[0][1] * m[2][0] - m[0][0] * m[2][1]) * d, (m[0][0] * m[1][1] - m[0][1] * m[1][0]) * d}}, {}};
    o.t = turned(o, a.t) * -1;
    return o;
}
inline X about(V3 a, double angle) {
    const double c = std::cos(angle), s = std::sin(angle), t = 1 - c;
    return {{{t * a.x * a.x + c, t * a.x * a.y - s * a.z, t * a.x * a.z + s * a.y}, {t * a.x * a.y + s * a.z, t * a.y * a.y + c, t * a.y * a.z - s * a.x},
             {t * a.x * a.z - s * a.y, t * a.y * a.z + s * a.x, t * a.z * a.z + c}}, {}};
}
inline X of_quat(const float* q) {
    const double x = q[0], y = q[1], z = q[2], w = q[3];
    return {{{1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)}, {2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)},
             {2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)}}, {}};
}
inline X of_rows(const float* f) { return {{{f[0], f[1], f[2]}, {f[4], f[5], f[6]}, {f[8], f[9], f[10]}}, {f[3], f[7], f[11]}}; }
inline void to_rows(const X& a, float* f) {
    const double t[3] = {a.t.x, a.t.y, a.t.z};
    for (int i = 0; i < 3; i++) { for (int j = 0; j < 3; j++) f[i * 4 + j] = float(a.r[i][j]); f[i * 4 + 3] = float(t[i]); }
}
/// The turn that takes a direction and what is square to it to two others
inline X between(V3 a, V3 n, V3 a2, V3 n2) {
    n = unit(n - a * dot(n, a), {0, 0, 1}), n2 = unit(n2 - a2 * dot(n2, a2), {0, 0, 1});
    return mul(columns(a2, n2, cross(a2, n2)), back(columns(a, n, cross(a, n))));
}
/// How far a turn goes about one axis
inline double twist(const X& m, V3 axis) {   // (of its part about the axis: where it takes a direction square to it)
    const V3 side = unit(cross(axis, std::fabs(axis.x) < .7 ? V3{1, 0, 0} : V3{0, 1, 0}));
    const V3 went = turned(m, side), flat = went - axis * dot(went, axis);
    return len(flat) > 1e-4 ? std::atan2(dot(cross(side, flat), axis), dot(side, flat)) : 0;
}
}   // namespace arms

/// The player as a picture of the world is drawn: their head and hands in the world. A hand is its grip: -z from the little finger to the thumb
/// along what it holds, x to the right when the palm looks to the left and the thumb is up
struct Stance {
    struct Hand { bool there = false; Pose at{{0, 0, 0}, {0, 0, 0, 1}}; float trigger = 0, grip = 0; };
    int age = 0;                 // (0 the child, 1 the adult)
    Pose head{{0, 0, 0}, {0, 0, 0, 1}};
    Hand hand[2];
};
/// A player's hand, in their own space (Stance's grip), and how long what is known of it is good for. A lost one stays where it was for half a second; one whose
/// controller lies somewhere (not moved, turned or touched for ten seconds) is no hand: they play with a DualSense
class Reach {
public:
    Stance::Hand hand;
    void update(bool there, bool seen, const Pose& at, float trigger, bool squeezed, bool touched, uint64_t now) {
        const float step = at_us_ ? std::min(float(now - std::min(now, at_us_)) * 1e-6f, .1f) : .1f;
        at_us_ = now;
        if (!there) return void((seen_us_ = used_us_ = 0, hand = {}));
        hand.trigger = trigger, hand.grip = std::clamp(hand.grip + (squeezed ? step : -step) / .08f, 0.f, 1.f);
        if (touched || !used_us_) used_us_ = now;
        if (seen) {
            seen_us_ = now, hand.at = at;
            float far = 0, same = at.quat[3] * lay_.quat[3];
            for (int k = 0; k < 3; k++) far += (at.pos[k] - lay_.pos[k]) * (at.pos[k] - lay_.pos[k]), same += at.quat[k] * lay_.quat[k];
            if (!(far < .01f * .01f) || !(std::fabs(same) > .9986f)) used_us_ = now, lay_ = at;   // (a centimetre, 6 degrees)
        }
        hand.there = seen_us_ && now - seen_us_ < 500000 && now - used_us_ < 10000000;
    }
private:
    Pose lay_{{0, 0, 0}, {0, 0, 0, 1}};
    uint64_t at_us_ = 0, seen_us_ = 0, used_us_ = 0;
};
/// What becomes of a thing the game draws (arms.cpp): As it has it; None: left out; Ours: with other bone matrices, and with `kept` of arms_indices() from `first` when
/// that is not 0; Part: only those, with the matrices it has. serial: another for each place of the hands
struct Piece { enum What { As, None, Ours, Part } what = As; uint32_t first = 0, kept = 0; uint64_t serial = 0; };
struct PieceAsked {
    uint64_t points;         // (the bytes of its first vertex stream)
    int count;               // (its indices)
    uint32_t matrices;       // (of its palette)
    uint64_t frame;
    const float *projection, *view_projection, *place, *palette;   // (the camera's; where the game's matrices are from; those, the first few)
};
/// The player's own file, once. False: none, or not whole: all stays as the game has it
bool arms_load(const char* path);
/// Whether a draw may be one of those: quick, asked for every one. a, b: the bytes of the two buffers a palette may be in
bool arms_may(uint64_t points, uint64_t a, uint64_t b);
Piece arms_piece(const PieceAsked& a, std::vector<float>& rows);
const uint32_t* arms_indices(size_t* n);
uint32_t arms_rows(uint32_t model);
constexpr uint32_t kThingRows = 24;   // (no thing he holds has more: a slingshot 19)
/// For the log: what was drawn since the last time
void arms_report();
/// His bones in the world for it. size: how much larger his arms are than the game's (the child's would be half the player's)
struct Posed { int age = 0; bool hand[2]{}; double size = 1; std::vector<arms::X> at; };

class Arms {
public:
    enum Kind : uint32_t { Sword = 1, Shield = 2, Worn = 3, Held = 4, Ranged = 5, Ocarina = 6 };
    /// A piece of Link, by what is drawn: which of indices() are his arms (none: nothing of it is)
    struct Mesh { uint32_t model = 0, points = 0, count = 0, first = 0, kept = 0; };
    struct Thing { uint32_t points = 0, matrices = 0, kind = 0; int root = 0; arms::X in[2][2]; };   // (against the left and the right wrist; for each age)

    bool ready() const { return !models_.empty(); }
    uint32_t matrices(uint32_t model) const { return model < models_.size() ? uint32_t(models_[model].follow.size()) : 0; }

    bool load(const uint8_t* bytes, size_t n) {
        *this = Arms{};
        const bool good = read(bytes, n);
        if (!good) *this = Arms{};
        return good;
    }
    /// points: the bytes of its first vertex stream, as the game binds it
    const Mesh* mesh(uint64_t points, int count, uint32_t matrices, int age) const {
        const auto r = by_points_.equal_range(points);
        for (auto i = r.first; i != r.second; ++i) {
            const Mesh& m = meshes_[i->second];
            const Model& o = models_[m.model];
            if (int64_t(m.count) == count && o.follow.size() == matrices && o.age == age) return &m;
        }
        return nullptr;
    }
    bool known(uint64_t points) const { return by_points_.count(points) || std::any_of(things_.begin(), things_.end(), [&](const Thing& t) { return t.points == points; }); }
    /// Whether a palette of that many matrices is one of his skeletons'
    bool his(uint32_t matrices) const { return std::any_of(models_.begin(), models_.end(), [&](const Model& m) { return m.follow.size() == matrices; }); }
    const std::vector<uint32_t>& indices() const { return indices_; }
    template <class F> void each_points(F f) const { for (const auto& i : by_points_) f(i.first); for (const Thing& t : things_) f(t.points); }
    const Thing* thing(uint64_t points, uint32_t matrices) const {
        for (const Thing& t : things_) if (t.points == points && (t.matrices == matrices || t.kind == Worn || t.kind == Ocarina)) return &t;
        return nullptr;
    }

    void pose(const Stance& s, Posed* p) const {
        using namespace arms;
        p->age = s.age == 1, p->hand[0] = p->hand[1] = false;
        const Link& l = link_[p->age];
        p->at.assign(l.bones.size(), X{});
        const V3 head = v3(s.head.pos), up{0, 1, 0};
        V3 ahead = turned(of_quat(s.head.quat), {0, 0, -1});
        ahead.y = 0, ahead = unit(ahead, {0, 0, -1});
        const V3 right = cross(ahead, up);
        const double size = p->size = std::clamp(kArm / std::max(l.arm[0].upper + l.arm[0].lower, 1e-3), .4, 4.);
        // his body as it stands at rest, its shoulders where the player's are: what joins the arms to it follows both
        const V3 sl = l.bones[l.arm[0].arm1].rest.t, sr = l.bones[l.arm[1].arm1].rest.t, across = unit(sr - sl, {-1, 0, 0}), front = unit(cross(up, across));
        X body = scaled(mul(columns(right, up, ahead), back(columns(across, unit(cross(across, front)), front))), size);
        body.t = head - up * kBelow - ahead * kBehind - turned(body, (sl + sr) * .5);
        for (size_t b = 0; b < l.bones.size(); b++) p->at[b] = mul(body, l.bones[b].rest);
        for (int side = 0; side < 2; side++) {
            const Arm& a = l.arm[side];
            const Stance::Hand& hand = s.hand[side];
            bool there = hand.there;
            for (const float v : hand.at.pos) there = there && std::isfinite(v) && std::fabs(v) < 1e6f;
            for (const float v : hand.at.quat) there = there && std::isfinite(v);
            if (!there) {   // (nothing of it, at its shoulder)
                X none = scaled(X{}, 0);
                none.t = p->at[a.arm1].t;
                for (const int b : a.all) p->at[b] = none;
                continue;
            }
            p->hand[side] = true;
            const double out = side ? 1 : -1;
            const X grip = of_quat(hand.at.quat), turn = mul(mul(grip, back(a.grip)), turn_of(l.bones[a.wrist].rest));
            double k = size, upper = a.upper * k, lower = a.lower * k, reach = (upper + lower) * .995;
            V3 shoulder = head + right * (out * kBeside) - up * kBelow - ahead * kBehind, wrist = v3(hand.at.pos) - turned(turn, a.palm) * k;
            double d = len(wrist - shoulder);
            if (d > reach) {   // further than his arm is long: the shoulder goes along a little, then the arm is longer, then the shoulder goes along
                shoulder = shoulder + unit(wrist - shoulder) * std::min(d - reach, kPull), d = len(wrist - shoulder);
                if (d > reach) {
                    const double more = std::min(d / reach, kLonger);
                    k *= more, upper *= more, lower *= more, reach *= more, wrist = v3(hand.at.pos) - turned(turn, a.palm) * k, d = len(wrist - shoulder);
                }
                if (d > reach) shoulder = wrist - unit(wrist - shoulder) * reach, d = reach;
            }
            d = std::clamp(d, std::fabs(upper - lower) + 1e-4, upper + lower);
            // the elbow: below, a little beside and behind
            const V3 to = unit(wrist - shoulder), pole = unit(up * -1 + right * (out * .55) - ahead * .4), bend = unit(pole - to * dot(pole, to), right * out);
            const double along = (upper * upper - lower * lower + d * d) / (2 * d), off = std::sqrt(std::max(upper * upper - along * along, 0.));
            const V3 elbow = shoulder + to * along + bend * off, d1 = unit(elbow - shoulder), d2 = unit(wrist - elbow);
            V3 hinge = cross(d1, d2);
            hinge = len(hinge) > 1e-5 ? unit(hinge) : unit(cross(d1, bend * -1));
            const auto lay = [&](int bone, const X& r, V3 at) { p->at[bone] = scaled(r, k), p->at[bone].t = at; };
            const X r1 = mul(between(a.d1, a.hinge, d1, hinge), turn_of(l.bones[a.arm1].rest)), r2 = mul(between(a.d2, a.hinge, d2, hinge), turn_of(l.bones[a.arm2].rest));
            lay(a.arm1, r1, shoulder), lay(a.arm2, r2, elbow), lay(a.wrist, turn, wrist);
            // the wrist's turn is shared along the forearm
            const X rest = mul(back(turn_of(l.bones[a.arm2].rest)), turn_of(l.bones[a.wrist].rest)), now = mul(back(r2), turn);
            const V3 forearm = turned(back(l.bones[a.arm2].rest), a.d2);
            const double twisted = twist(mul(now, back(rest)), forearm);
            const double tr = pressed(hand.trigger), gr = pressed(hand.grip), th = std::max(tr, gr);
            double curl[5][3] = {{.10 + .35 * th, .10 + .35 * th, .15 + .50 * th}, {.20 + 1.05 * tr, .30 + 1.25 * tr, .20 + .75 * tr}};
            for (int f = 2; f < 5; f++) curl[f][0] = .25 + 1.10 * gr, curl[f][1] = .35 + 1.25 * gr, curl[f][2] = .25 + .75 * gr;
            for (const int b : a.all) {
                if (b == a.arm1 || b == a.arm2 || b == a.wrist) continue;
                const Bone& bone = l.bones[b];
                X local = bone.local;
                for (int f = 0; f < 5; f++) for (int j = 0; j < 3; j++) if (a.finger[f][j] == b) local = bent(local, unit(turned(back(bone.rest), a.flex[f])), curl[f][j]);
                for (int t = 0; t < 2; t++) if (a.twist[t] == b && bone.parent == a.arm2) local = bent(local, unit(turned(back(bone.local), forearm)), twisted * a.share[t]);
                p->at[b] = mul(p->at[bone.parent], local);
            }
        }
    }
    /// A piece's matrices for it; offset: what the game takes off every place in them. False: they are not that piece's
    bool write(const Posed& p, uint32_t model, const float offset[3], float* out, uint32_t n) const {
        using namespace arms;
        if (model >= models_.size() || models_[model].follow.size() != n || p.at.size() != link_[models_[model].age].bones.size()) return false;
        const V3 off = v3(offset);
        for (const Follow& f : models_[model].follow) {
            X m = mul(p.at[f.bone], f.by);
            m.t = m.t - off, to_rows(m, out), out += 12;
        }
        return true;
    }
    /// What he holds, moved from where the game has it into that hand (n matrices, all as one). False: that hand is not there
    bool put(const Posed& p, const Thing& t, int side, const float offset[3], const float* in, float* out, uint32_t n) const {
        using namespace arms;
        if (!p.hand[side] || t.root < 0 || n == 0) return false;
        const V3 off = v3(offset);
        X game = of_rows(in + 12 * (uint32_t(t.root) < n ? t.root : 0));
        game.t = game.t + off;
        const X move = mul(mul(p.at[link_[p.age].arm[side].wrist], t.in[p.age][side]), inverse(game));
        for (uint32_t i = 0; i < n; i++) {
            X m = of_rows(in + 12 * i);
            m.t = m.t + off, m = mul(move, m), m.t = m.t - off, to_rows(m, out + 12 * i);
        }
        return true;
    }

    // (for the tests)
    bool bone(const Posed& p, std::string_view name, float* rows) const { const int b = link_[p.age].find(name); if (b >= 0) arms::to_rows(p.at[b], rows); return b >= 0; }
    bool rest(int age, std::string_view name, float* rows) const { const int b = link_[age].find(name); if (b >= 0) arms::to_rows(link_[age].bones[b].rest, rows); return b >= 0; }
    int matrix_of(int age, std::string_view name) const {
        const auto& f = models_[age].follow;
        for (size_t i = 0; i < f.size(); i++) if (f[i].bone == link_[age].find(name)) return int(i);
        return -1;
    }

private:
    static constexpr double kArm = .50, kBeside = .17, kBelow = .20, kBehind = .07, kPull = .12, kLonger = 1.35;   // (metres, shoulder to wrist; the shoulders from the eyes)
    struct Bone { std::string name; int parent = -1; arms::X local, rest; };
    struct Arm {
        int arm1 = -1, arm2 = -1, wrist = -1, finger[5][3], twist[2] = {-1, -1};
        double upper = 0, lower = 0, share[2] = {.45, .85};
        arms::V3 d1, d2, hinge, palm, flex[5];   // (at rest: which way each half goes, the elbow's axis; the middle of the palm from the wrist; what each finger bends about)
        arms::X grip;                            // (at rest: a grip's axes laid on his hand)
        std::vector<int> all;
    };
    struct Link {
        std::vector<Bone> bones;
        Arm arm[2];
        int find(std::string_view name) const { for (size_t i = 0; i < bones.size(); i++) if (bones[i].name == name) return int(i); return -1; }
    };
    struct Follow { int bone = 0; arms::X by; };
    struct Model { int age = 0; std::vector<Follow> follow; };
    Link link_[2];
    std::vector<Model> models_;
    std::vector<Mesh> meshes_;
    std::vector<uint32_t> indices_;
    std::vector<Thing> things_;
    std::unordered_multimap<uint64_t, uint32_t> by_points_;

    static arms::V3 v3(const float* p) { return {p[0], p[1], p[2]}; }
    static double pressed(float v) { return v > 0 ? std::min(double(v), 1.) : 0; }
    static arms::X bent(arms::X m, arms::V3 axis, double by) { const arms::V3 t = m.t; m = arms::mul(arms::turn_of(m), arms::about(axis, by)), m.t = t; return m; }

    static bool measure(Link& l) {
        using namespace arms;
        for (int side = 0; side < 2; side++) {
            const std::string s = side ? "_R" : "_L";
            Arm& a = l.arm[side];
            a.arm1 = l.find("Arm_1" + s), a.arm2 = l.find("Arm_2" + s), a.wrist = l.find("Wrist" + s);
            for (int f = 0; f < 5; f++) for (int j = 0; j < 3; j++) a.finger[f][j] = l.find(std::string("Finger_") + char('A' + f) + "_" + char('1' + j) + s);
            a.twist[0] = l.find("Ph_Wrist_Assist_A" + s), a.twist[1] = l.find("Ph_Wrist_Assist_B" + s);
            if (a.arm1 < 0 || a.arm2 < 0 || a.wrist < 0) return false;
            for (const auto& f : a.finger) if (f[0] < 0 || f[1] < 0) return false;
            std::vector<char> under(l.bones.size(), 0);
            for (size_t i = 0; i < l.bones.size(); i++)
                if ((under[i] = int(i) == a.arm1 || (l.bones[i].parent >= 0 && under[l.bones[i].parent]))) a.all.push_back(int(i));
            if (!under[a.arm2] || !under[a.wrist]) return false;
            const auto at = [&](int b) { return l.bones[b].rest.t; };
            a.d1 = at(a.arm2) - at(a.arm1), a.d2 = at(a.wrist) - at(a.arm2), a.upper = len(a.d1), a.lower = len(a.d2);
            if (!(a.upper > .01) || !(a.lower > .01)) return false;
            a.d1 = unit(a.d1), a.d2 = unit(a.d2), a.hinge = unit(cross(a.d1, {0, 0, 1}));   // (he looks along z: the elbow folds forward)
            const V3 fingers = unit(at(a.finger[2][0]) - at(a.wrist));
            V3 thumb = at(a.finger[1][0]) - at(a.finger[4][0]);
            thumb = unit(thumb - fingers * dot(thumb, fingers));
            const V3 x = cross(fingers, thumb), palm = side ? x * -1 : x;
            a.grip = columns(x, fingers * -1, thumb * -1);
            a.palm = turned(back(l.bones[a.wrist].rest), (at(a.finger[2][0]) - at(a.wrist)) * .62);
            for (int f = 1; f < 5; f++) a.flex[f] = unit(cross(unit(at(a.finger[f][1]) - at(a.finger[f][0]), fingers), palm));
            a.flex[0] = unit(cross(unit(at(a.finger[0][1]) - at(a.finger[0][0]), fingers), unit(unit(at(a.finger[1][0]) - at(a.finger[0][1])) + palm * .6)));
            for (int t = 0; t < 2; t++)
                if (a.twist[t] >= 0 && l.bones[a.twist[t]].parent == a.arm2)
                    a.share[t] = std::clamp(dot(l.bones[a.twist[t]].local.t, turned(back(l.bones[a.arm2].rest), a.d2)) / a.lower, .2, 1.);
        }
        return true;
    }
    bool read(const uint8_t* b, size_t size) {
        using namespace arms;
        size_t at = 0;
        const auto take = [&](void* to, size_t n) { if (!b || n > size - at) return false; std::memcpy(to, b + at, n), at += n; return true; };
        const auto number = [&](uint32_t* v, uint32_t most) { return take(v, 4) && *v <= most; };
        const auto place = [&](X* x) { float f[12]; if (!take(f, sizeof f)) return false; for (const float v : f) if (!std::isfinite(v)) return false; *x = of_rows(f); return true; };
        char magic[4];
        uint32_t n = 0;
        if (!take(magic, 4) || std::memcmp(magic, "HYA2", 4)) return false;
        for (Link& l : link_) {
            if (!number(&n, 1024)) return false;
            for (uint32_t i = 0; i < n; i++) {
                Bone o;
                char name[33]{};
                int32_t parent = 0;
                if (!take(name, 32) || !take(&parent, 4) || !place(&o.local) || parent < -1 || parent >= int32_t(i)) return false;
                o.name = name, o.parent = parent, o.rest = parent < 0 ? o.local : mul(l.bones[parent].rest, o.local), l.bones.push_back(std::move(o));
            }
            if (!measure(l)) return false;
        }
        if (!number(&n, 64) || n < 2) return false;
        for (uint32_t i = 0, age, rows; i < n; i++) {
            if (!number(&age, 1) || !number(&rows, 1024)) return false;
            Model m;
            m.age = int(age), m.follow.resize(rows);
            for (Follow& f : m.follow) if (!take(&f.bone, 4) || f.bone < 0 || size_t(f.bone) >= link_[age].bones.size() || !place(&f.by)) return false;
            models_.push_back(std::move(m));
        }
        if (!number(&n, 8192)) return false;
        for (uint32_t i = 0; i < n; i++) {
            Mesh m;
            if (!number(&m.model, uint32_t(models_.size() - 1)) || !take(&m.points, 4) || !number(&m.count, 1u << 24) || !number(&m.kept, m.count) || m.kept % 3) return false;
            if (m.kept * size_t(4) > size - at) return false;
            m.first = uint32_t(indices_.size()), indices_.resize(indices_.size() + m.kept);
            if (m.kept && !take(&indices_[m.first], m.kept * size_t(4))) return false;
            by_points_.emplace(m.points, uint32_t(meshes_.size())), meshes_.push_back(m);
        }
        if (!number(&n, 1024)) return false;
        for (uint32_t i = 0; i < n; i++) {
            Thing t;
            if (!take(&t.points, 4) || !number(&t.matrices, 1024) || !number(&t.kind, 6) || !take(&t.root, 4)) return false;
            for (auto& age : t.in) for (X& x : age) if (!place(&x)) return false;
            things_.push_back(t);
        }
        return at == size;
    }
};

}   // namespace headset
