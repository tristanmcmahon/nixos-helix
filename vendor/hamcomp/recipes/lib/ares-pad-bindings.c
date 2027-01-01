/* ares-pad-bindings: print ares "Virtual Gamepad 1" assignments for the first SDL gamepad, one "Key: value" per line.
 *
 * ares binds raw SDL joystick inputs by identifier "<SDL joystick GUID>/<slot>/<group>/<input>[/Lo|/Hi]"
 * (ruby/input/joypad/sdl.cpp, desktop-ui/input/input.cpp in ares v148). This asks SDL's own gamepad database how
 * the connected controller's raw inputs map to the standard gamepad, so DualSense and DualSense Edge over USB or
 * Bluetooth are bound without the owner mapping buttons. Same SDL3 as ares, same environment hamComp gives ares.
 * Prints nothing (exit 3) when no gamepad is connected: the launcher then keeps the bindings it already has. */
#include <SDL3/SDL.h>
#include <stdio.h>
#include <string.h>

enum { AXIS = 0, HAT = 1, BUTTON = 3 };   /* HID::Joypad::GroupID */

static char ident[96];

static int raw(const SDL_GamepadBinding *b, char *out, size_t n, int want_hi) {
    switch (b->input_type) {
    case SDL_GAMEPAD_BINDTYPE_BUTTON:
        return snprintf(out, n, "%s/%d/%d", ident, BUTTON, b->input.button) > 0;
    case SDL_GAMEPAD_BINDTYPE_AXIS: {
        int lo = b->input.axis.axis_min, top = b->input.axis.axis_max, hi;
        if ((lo < 0 && top > 0) || (lo > 0 && top < 0))
            hi = (lo > top) ? !want_hi : want_hi;          /* a full raw axis: pick the half, minding inversion */
        else
            hi = (lo > 0 || top > 0);                       /* a half raw axis: its own sign */
        return snprintf(out, n, "%s/%d/%d/%s", ident, AXIS, b->input.axis.axis, hi ? "Hi" : "Lo") > 0;
    }
    case SDL_GAMEPAD_BINDTYPE_HAT: {
        int m = b->input.hat.hat_mask, h = b->input.hat.hat;
        int idx = 2 * h + ((m & (SDL_HAT_UP | SDL_HAT_DOWN)) ? 1 : 0);
        int hi = (m & (SDL_HAT_RIGHT | SDL_HAT_DOWN)) ? 1 : 0;
        return snprintf(out, n, "%s/%d/%d/%s", ident, HAT, idx, hi ? "Hi" : "Lo") > 0;
    }
    default:
        return 0;
    }
}

/* A mapping may split one output axis into two half bindings ("-a0"/"+a0"): take the half that is wanted. */
static int half_ok(const SDL_GamepadBinding *b, int want_hi) {
    int lo = b->output.axis.axis_min, top = b->output.axis.axis_max;
    if (lo < 0 && top > 0) return 1;
    return want_hi ? (top > 0 || lo > 0) : (lo < 0 || top < 0);
}

static const struct { int button; const char *key; } BUTTONS[] = {
    {SDL_GAMEPAD_BUTTON_DPAD_UP, "Pad.Up"}, {SDL_GAMEPAD_BUTTON_DPAD_DOWN, "Pad.Down"},
    {SDL_GAMEPAD_BUTTON_DPAD_LEFT, "Pad.Left"}, {SDL_GAMEPAD_BUTTON_DPAD_RIGHT, "Pad.Right"},
    {SDL_GAMEPAD_BUTTON_BACK, "Select"}, {SDL_GAMEPAD_BUTTON_START, "Start"},
    {SDL_GAMEPAD_BUTTON_SOUTH, "A..South"}, {SDL_GAMEPAD_BUTTON_EAST, "B..East"},
    {SDL_GAMEPAD_BUTTON_WEST, "X..West"}, {SDL_GAMEPAD_BUTTON_NORTH, "Y..North"},
    {SDL_GAMEPAD_BUTTON_LEFT_SHOULDER, "L-Bumper"}, {SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER, "R-Bumper"},
    {SDL_GAMEPAD_BUTTON_LEFT_STICK, "L-Stick..Click"}, {SDL_GAMEPAD_BUTTON_RIGHT_STICK, "R-Stick..Click"},
    {SDL_GAMEPAD_BUTTON_GUIDE, "@QuitEmulator"},
};
static const struct { int axis; int hi; const char *key; } AXES[] = {
    {SDL_GAMEPAD_AXIS_LEFT_TRIGGER, 1, "L-Trigger"}, {SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1, "R-Trigger"},
    {SDL_GAMEPAD_AXIS_LEFTY, 0, "L-Up"}, {SDL_GAMEPAD_AXIS_LEFTY, 1, "L-Down"},
    {SDL_GAMEPAD_AXIS_LEFTX, 0, "L-Left"}, {SDL_GAMEPAD_AXIS_LEFTX, 1, "L-Right"},
    {SDL_GAMEPAD_AXIS_RIGHTY, 0, "R-Up"}, {SDL_GAMEPAD_AXIS_RIGHTY, 1, "R-Down"},
    {SDL_GAMEPAD_AXIS_RIGHTX, 0, "R-Left"}, {SDL_GAMEPAD_AXIS_RIGHTX, 1, "R-Right"},
};

int main(int argc, char **argv) {
    if (!SDL_Init(SDL_INIT_GAMEPAD)) { fprintf(stderr, "SDL: %s\n", SDL_GetError()); return 2; }
    if (argc > 1 && strcmp(argv[1], "--self-test") == 0) {
        /* A virtual DualSense-shaped gamepad (Sony 054c:0ce6): proves the mapping logic without a physical device. */
        SDL_VirtualJoystickDesc d;
        SDL_INIT_INTERFACE(&d);
        d.type = SDL_JOYSTICK_TYPE_GAMEPAD; d.naxes = SDL_GAMEPAD_AXIS_COUNT; d.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
        d.vendor_id = 0x054c; d.product_id = 0x0ce6; d.name = "hamComp self-test pad";
        if (!SDL_AttachVirtualJoystick(&d)) { fprintf(stderr, "SDL: %s\n", SDL_GetError()); return 2; }
    }
    int n = 0;
    SDL_JoystickID *sticks = SDL_GetJoysticks(&n);
    SDL_JoystickID chosen = 0;
    int slot = 0;
    char seen[16][64];
    int nseen = 0;
    for (int i = 0; sticks && i < n; i++) {   /* ares's identity: GUID string, slot = earlier sticks with the same */
        char guid[64] = {0};
        SDL_GUIDToString(SDL_GetJoystickGUIDForID(sticks[i]), guid, sizeof guid);
        int same = 0;
        for (int k = 0; k < nseen; k++) same += strcmp(seen[k], guid) == 0;
        if (nseen < 16) strcpy(seen[nseen++], guid);
        if (!chosen && SDL_IsGamepad(sticks[i]) && strcmp(guid, "00000000000000000000000000000000") != 0) {
            chosen = sticks[i]; slot = same;
            snprintf(ident, sizeof ident, "%s/%d", guid, slot);
        }
    }
    SDL_free(sticks);
    if (!chosen) { SDL_Quit(); return 3; }
    SDL_Gamepad *pad = SDL_OpenGamepad(chosen);
    if (!pad) { fprintf(stderr, "SDL: %s\n", SDL_GetError()); SDL_Quit(); return 2; }
    int count = 0;
    SDL_GamepadBinding **binds = SDL_GetGamepadBindings(pad, &count);
    char value[160];
    for (size_t k = 0; k < sizeof BUTTONS / sizeof *BUTTONS; k++)
        for (int i = 0; i < count; i++)
            if (binds[i]->output_type == SDL_GAMEPAD_BINDTYPE_BUTTON && binds[i]->output.button == BUTTONS[k].button
                && raw(binds[i], value, sizeof value, 1)) { printf("%s: %s;;\n", BUTTONS[k].key, value); break; }
    for (size_t k = 0; k < sizeof AXES / sizeof *AXES; k++)
        for (int i = 0; i < count; i++)
            if (binds[i]->output_type == SDL_GAMEPAD_BINDTYPE_AXIS && binds[i]->output.axis.axis == AXES[k].axis
                && half_ok(binds[i], AXES[k].hi) && raw(binds[i], value, sizeof value, AXES[k].hi)) { printf("%s: %s;;\n", AXES[k].key, value); break; }
    printf("Rumble: %s/%d/0;;\n", ident, BUTTON);   /* ares rumbles the device a button binding names */
    printf("#name: %s\n", SDL_GetGamepadName(pad) ? SDL_GetGamepadName(pad) : "gamepad");
    SDL_free(binds);
    SDL_CloseGamepad(pad);
    SDL_Quit();
    return 0;
}
