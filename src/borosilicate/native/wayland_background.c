// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 noblecloud <git@nble.cloud>
//
// Native shim for the Wayland ext-background-effect-v1 protocol (testing phase).
// Built with wayland-scanner output from ext-background-effect-v1.xml and loaded with ctypes.
// All Wayland objects live on Qt's own display connection and default event queue, so the shim
// never blocks or reads the socket itself: Qt's event loop dispatches our listeners in order.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <wayland-client.h>

#include "ext-background-effect-client-protocol.h"

#define BSG_BLUR_CAPABILITY 1u

#define BSG_EVENT_READY 1
#define BSG_EVENT_UNAVAILABLE 2
#define BSG_EVENT_CAPABILITIES 3

typedef void (*bsg_event_fn)(void *user_data, int event, uint32_t flags);

struct bsg_wayland {
	struct wl_display *display;
	struct wl_surface *surface;
	struct wl_registry *registry;
	struct wl_compositor *compositor;
	struct ext_background_effect_manager_v1 *manager;
	struct ext_background_effect_surface_v1 *effect;
	struct wl_callback *sync_callback;
	bsg_event_fn callback;
	void *user_data;
	uint32_t capabilities;
	int caps_seen;
	int ready;
	int failed;
	int sync_stage;
	int creating;
	int unavailable_notified;
	int32_t rx, ry, rw, rh;
	int has_region;
	char error[200];
};

static void emit_event(struct bsg_wayland *h, int event, uint32_t flags)
{
	if (h && !h->creating && h->callback)
		h->callback(h->user_data, event, flags);
}

static void set_error(struct bsg_wayland *h, const char *message)
{
	if (!h)
		return;
	snprintf(h->error, sizeof(h->error), "%s", message);
}

static void notify_unavailable(struct bsg_wayland *h, const char *message)
{
	set_error(h, message);
	h->unavailable_notified = 1;
	emit_event(h, BSG_EVENT_UNAVAILABLE, 0);
}

static void fail(struct bsg_wayland *h, const char *message)
{
	if (!h || h->failed)
		return;
	h->failed = 1;
	notify_unavailable(h, message);
}

static void apply_region(struct bsg_wayland *h)
{
	if (!h || !h->effect || !h->compositor || !h->has_region)
		return;
	if (h->rw <= 0 || h->rh <= 0) {
		ext_background_effect_surface_v1_set_blur_region(h->effect, NULL);
		return;
	}
	struct wl_region *region = wl_compositor_create_region(h->compositor);
	if (!region)
		return;
	wl_region_add(region, h->rx, h->ry, h->rw, h->rh);
	ext_background_effect_surface_v1_set_blur_region(h->effect, region);
	wl_region_destroy(region);
	if (h->display)
		wl_display_flush(h->display);
}

static void maybe_create_effect(struct bsg_wayland *h)
{
	if (!h || h->failed || h->effect || !h->manager || !h->compositor || !h->surface)
		return;
	if (!h->caps_seen || !(h->capabilities & BSG_BLUR_CAPABILITY))
		return;
	h->effect = ext_background_effect_manager_v1_get_background_effect(h->manager, h->surface);
	if (!h->effect) {
		fail(h, "could not create the background effect object");
		return;
	}
	apply_region(h);
	h->ready = 1;
	h->unavailable_notified = 0;
	emit_event(h, BSG_EVENT_READY, h->capabilities);
}

static void manager_capabilities(void *data, struct ext_background_effect_manager_v1 *manager,
				 uint32_t flags)
{
	(void)manager;
	struct bsg_wayland *h = data;
	if (!h || h->failed)
		return;
	h->capabilities = flags;
	h->caps_seen = 1;
	if (flags & BSG_BLUR_CAPABILITY) {
		if (!h->effect)
			maybe_create_effect(h);
		else
			emit_event(h, BSG_EVENT_CAPABILITIES, flags);
	} else if (h->ready) {
		emit_event(h, BSG_EVENT_CAPABILITIES, flags);
	}
}

static const struct ext_background_effect_manager_v1_listener manager_listener = {
	.capabilities = manager_capabilities,
};

static void registry_global(void *data, struct wl_registry *registry, uint32_t name,
			    const char *interface, uint32_t version)
{
	struct bsg_wayland *h = data;
	if (!h)
		return;
	if (strcmp(interface, wl_compositor_interface.name) == 0 && !h->compositor) {
		h->compositor = wl_registry_bind(registry, name, &wl_compositor_interface, 1);
	} else if (strcmp(interface, ext_background_effect_manager_v1_interface.name) == 0 && !h->manager) {
		uint32_t bind_version = version < 1u ? 1u : 1u;
		h->manager = wl_registry_bind(registry, name, &ext_background_effect_manager_v1_interface,
					      bind_version);
		if (h->manager)
			ext_background_effect_manager_v1_add_listener(h->manager, &manager_listener, h);
	}
	maybe_create_effect(h);
}

static void registry_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
	(void)data;
	(void)registry;
	(void)name;
}

static const struct wl_registry_listener registry_listener = {
	.global = registry_global,
	.global_remove = registry_global_remove,
};

static const struct wl_callback_listener sync_listener;

static void sync_done(void *data, struct wl_callback *callback, uint32_t time)
{
	(void)time;
	struct bsg_wayland *h = data;
	if (callback) {
		wl_callback_destroy(callback);
		if (h && h->sync_callback == callback)
			h->sync_callback = NULL;
	}
	if (!h || h->failed)
		return;
	if (h->sync_stage == 1) {
		if (h->registry) {
			wl_registry_destroy(h->registry);
			h->registry = NULL;
		}
		if (!h->manager) {
			fail(h, "compositor does not advertise ext-background-effect-v1");
			return;
		}
		if (!h->compositor) {
			fail(h, "wl_compositor unavailable");
			return;
		}
		// The manager bind was sent while dispatching the registry globals. A second sync is
		// answered after the compositor's initial capabilities event for that bind.
		h->sync_stage = 2;
		h->sync_callback = wl_display_sync(h->display);
		if (!h->sync_callback) {
			fail(h, "could not sync with the Wayland display");
			return;
		}
		wl_callback_add_listener(h->sync_callback, &sync_listener, h);
		wl_display_flush(h->display);
		return;
	}
	if (h->sync_stage == 2 && !h->ready) {
		if (h->caps_seen && !(h->capabilities & BSG_BLUR_CAPABILITY))
			notify_unavailable(h, "compositor does not advertise the blur capability");
		else if (!h->caps_seen)
			notify_unavailable(h, "compositor did not send background effect capabilities");
		else
			notify_unavailable(h, "could not create the background effect object");
	}
}

static const struct wl_callback_listener sync_listener = {
	.done = sync_done,
};

// Exported C API (called from ctypes).
int bsg_wl_available(void)
{
	return 1;
}

void *bsg_wl_create(void *display_ptr, void *surface_ptr, void *callback_ptr, void *user_data)
{
	struct bsg_wayland *h = calloc(1, sizeof(*h));
	if (!h)
		return NULL;
	h->display = (struct wl_display *)display_ptr;
	h->surface = (struct wl_surface *)surface_ptr;
	h->callback = (bsg_event_fn)callback_ptr;
	h->user_data = user_data;
	h->sync_stage = 1;
	h->creating = 1;
	set_error(h, "background effect not ready");
	if (!h->display || !h->surface) {
		fail(h, "missing Wayland display or surface");
		h->creating = 0;
		return h;
	}
	h->registry = wl_display_get_registry(h->display);
	if (!h->registry) {
		fail(h, "could not get the Wayland registry");
		h->creating = 0;
		return h;
	}
	wl_registry_add_listener(h->registry, &registry_listener, h);
	h->sync_callback = wl_display_sync(h->display);
	if (!h->sync_callback) {
		fail(h, "could not sync with the Wayland display");
		h->creating = 0;
		return h;
	}
	wl_callback_add_listener(h->sync_callback, &sync_listener, h);
	wl_display_flush(h->display);
	h->creating = 0;
	return h;
}

int bsg_wl_set_blur_region(void *handle, int32_t x, int32_t y, int32_t width, int32_t height)
{
	struct bsg_wayland *h = handle;
	if (!h || h->failed)
		return -1;
	h->rx = x;
	h->ry = y;
	h->rw = width;
	h->rh = height;
	h->has_region = 1;
	if (h->effect)
		apply_region(h);
	return 0;
}

int bsg_wl_failed(void *handle)
{
	struct bsg_wayland *h = handle;
	return h ? h->failed : 1;
}

void bsg_wl_destroy(void *handle)
{
	struct bsg_wayland *h = handle;
	if (!h)
		return;
	h->callback = NULL;
	if (h->sync_callback) {
		wl_callback_destroy(h->sync_callback);
		h->sync_callback = NULL;
	}
	if (h->effect) {
		ext_background_effect_surface_v1_destroy(h->effect);
		h->effect = NULL;
	}
	if (h->manager) {
		ext_background_effect_manager_v1_destroy(h->manager);
		h->manager = NULL;
	}
	if (h->compositor) {
		wl_compositor_destroy(h->compositor);
		h->compositor = NULL;
	}
	if (h->registry) {
		wl_registry_destroy(h->registry);
		h->registry = NULL;
	}
	if (h->display)
		wl_display_flush(h->display);
	free(h);
}

const char *bsg_wl_last_error(void *handle)
{
	struct bsg_wayland *h = handle;
	if (!h)
		return "no Wayland handle";
	return h->error;
}
