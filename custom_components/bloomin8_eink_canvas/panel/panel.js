import { LitElement, html, nothing } from "https://cdn.jsdelivr.net/npm/lit@3.3.1/+esm";
import "https://cdn.jsdelivr.net/npm/@awesome.me/webawesome@3.1.0/dist-cdn/components/button/button.js";

const DOMAIN = "bloomin8_eink_canvas";
const NEXT_TRACK = 32;
const stylesheet = new URL("./panel.css", import.meta.url);
stylesheet.search = new URL(import.meta.url).search;
const theme = document.createElement("link");
theme.rel = "stylesheet";
theme.href = "https://cdn.jsdelivr.net/npm/@awesome.me/webawesome@3.1.0/dist-cdn/styles/webawesome.css";
document.head.append(theme);

class Bloomin8LibraryPanel extends LitElement {
  static properties = {
    narrow: { type: Boolean },
    _frames: { state: true },
    _frameId: { state: true },
    _busy: { state: true },
    _error: { state: true },
    _notice: { state: true },
    _tab: { state: true },
    _galleries: { state: true },
    _gallery: { state: true },
    _images: { state: true },
    _nextPage: { state: true },
    _playlists: { state: true },
    _draft: { state: true },
    _dirty: { state: true },
    _adding: { state: true },
    _dropIndex: { state: true },
    _canAdvance: { state: true },
  };

  constructor() {
    super();
    this._tab = "galleries";
    this._frames = [];
    this._galleries = [];
    this._images = [];
    this._playlists = [];
  }

  set hass(hass) {
    this._hass = hass;
    const dark = Boolean(hass.themes?.darkMode);
    document.documentElement.classList.toggle("wa-dark", dark);
    this.toggleAttribute("dark", dark);
    this._updateNextTrack();
    this._initialize();
  }

  connectedCallback() {
    super.connectedCallback();
    this._initialize();
  }

  _initialize() {
    if (!this._hass || !this.isConnected || this._initialized) return;
    this._initialized = true;
    this._run(async () => {
      this._frames = await this._hass.callWS({ type: `${DOMAIN}/frames` });
      if (this._frames.length) await this._selectFrame(this._frames[0].id);
    });
  }

  _call(command, fields = {}) {
    return this._hass.callWS({
      type: `${DOMAIN}/${command}`,
      entry_id: this._frameId,
      ...fields,
    });
  }

  _update(operation, fields = {}) {
    return this._call("library/update", { update: { operation, ...fields } });
  }

  async _run(action) {
    if (this._busy) return;
    this._error = "";
    this._notice = "";
    this._busy = true;
    try {
      await action();
    } catch (error) {
      this._error = error?.message || String(error);
    } finally {
      this._busy = false;
    }
  }

  _canLeaveDraft() {
    return !this._dirty || window.confirm("Discard unsaved playlist changes?");
  }

  async _selectFrame(id) {
    this._frameId = id;
    this._updateNextTrack();
    this._galleries = [];
    this._playlists = [];
    this._gallery = undefined;
    this._images = [];
    this._nextPage = undefined;
    this._closeDraft();
    if (this._tab === "galleries") await this._loadGalleries();
    else await this._loadPlaylists();
  }

  _updateNextTrack() {
    const entityId = this._frames.find((frame) => frame.id === this._frameId)?.entity_id;
    const player = this._hass.states?.[entityId];
    this._canAdvance = Boolean(player?.attributes.supported_features & NEXT_TRACK);
  }

  _switchFrame(event) {
    const select = event.target;
    if (this._canLeaveDraft()) this._run(() => this._selectFrame(select.value));
    else select.value = this._frameId;
  }

  _openTab(tab) {
    if (tab === this._tab) return;
    this._run(async () => {
      this._tab = tab;
      if (tab === "galleries" && !this._galleries.length) await this._loadGalleries();
      if (tab === "playlists" && !this._playlists.length) await this._loadPlaylists();
    });
  }

  async _loadGalleries({ select } = {}) {
    const galleries = await this._call("galleries");
    const previous = this._galleries;
    this._galleries = galleries.map(({ name }) => name);
    if (select && !this._galleries.includes(select)) {
      select = this._galleries.find((name) => !previous.includes(name));
    }
    const gallery = [select, this._gallery, "default"].find((name) =>
      this._galleries.includes(name)
    ) ?? this._galleries[0];
    await this._openGallery(gallery);
  }

  async _openGallery(gallery) {
    this._gallery = gallery;
    this._images = [];
    this._nextPage = undefined;
    if (gallery) await this._loadImages();
  }

  async _loadImages(page = {}) {
    const result = await this._call("galleries", { name: this._gallery, ...page });
    const alreadyLoaded = new Set(this._images.map(({ path }) => path));
    this._images = [...this._images, ...result.images.filter(({ path }) => !alreadyLoaded.has(path))];
    this._nextPage = result.next_page;
  }

  _createGallery(event) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get("name").trim();
    if (!name) return;
    const form = event.currentTarget;
    this._run(async () => {
      await this._update("create_gallery", { name });
      form.reset();
      await this._loadGalleries({ select: name });
      this._notice = "Gallery created.";
    });
  }

  _deleteGallery() {
    const name = this._gallery;
    if (!window.confirm(`Delete “${name}” and all its image files?`)) return;
    this._run(async () => {
      await this._update("delete_gallery", { name });
      await this._loadGalleries();
      this._notice = "Gallery deleted.";
    });
  }

  _upload(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    if (!data.get("image")?.size) return;
    data.set("gallery", this._gallery);
    this._run(async () => {
      const response = await this._hass.fetchWithAuth(
        `/api/${DOMAIN}/${encodeURIComponent(this._frameId)}/image`,
        { method: "POST", body: data }
      );
      if (!response.ok) throw new Error(await response.text() || "The upload failed.");
      form.reset();
      this._notice = "Image uploaded.";
      await this._openGallery(this._gallery);
    });
  }

  _deleteImage(image) {
    if (!window.confirm(`Delete “${image.name}” from the frame?`)) return;
    this._run(async () => {
      await this._update("delete_image", { path: image.path });
      this._images = this._images.filter(({ path }) => path !== image.path);
      this._notice = "Image deleted.";
    });
  }

  async _loadPlaylists(refresh = false) {
    const playlists = await this._call("playlists", { refresh });
    this._playlists = playlists.map(({ name }) => name);
  }

  _openPlaylist(name) {
    if (!this._canLeaveDraft()) return;
    this._run(async () => {
      const playlist = await this._call("playlists", { name });
      this._editPlaylist(playlist, name);
    });
  }

  _editPlaylist(playlist = {}, originalName = "") {
    this._draft = {
      originalName,
      name: playlist.name ?? originalName,
      type: playlist.type ?? "duration",
      time_offset: playlist.time_offset ?? "",
      items: playlist.list ?? [],
    };
    this._dirty = false;
    this._adding = false;
  }

  _closeDraft() {
    this._draft = undefined;
    this._dirty = false;
    this._adding = false;
  }

  _changeDraft(changes) {
    this._draft = { ...this._draft, ...changes };
    this._dirty = true;
  }

  _updateItem(index, changes) {
    this._changeDraft({
      items: this._draft.items.map((item, position) => position === index ? { ...item, ...changes } : item),
    });
  }

  _addImages() {
    this._run(async () => {
      if (!this._galleries.length) await this._loadGalleries();
      else if (this._gallery && !this._images.length) await this._openGallery(this._gallery);
      this._adding = true;
    });
  }

  _addItem(image) {
    this._changeDraft({
      items: [...this._draft.items, { ...image, name: image.path, duration: 60, time: "00:00:00" }],
    });
  }

  _moveItem(from, to) {
    if (this._busy || from === to || to < 0 || to >= this._draft.items.length) return;
    const items = [...this._draft.items];
    const [item] = items.splice(from, 1);
    items.splice(to, 0, item);
    this._changeDraft({ items });
  }

  _dragStart(event, index) {
    this._dragIndex = index;
    event.dataTransfer.setData("text/plain", String(index));
    event.dataTransfer.effectAllowed = "move";
  }

  _dragOver(event, index) {
    if (this._dragIndex === undefined) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    this._dropIndex = index;
  }

  _drop(event, index) {
    event.preventDefault();
    if (this._dragIndex !== undefined) this._moveItem(this._dragIndex, index);
    this._endDrag();
  }

  _endDrag() {
    this._dragIndex = undefined;
    this._dropIndex = undefined;
  }

  _savePlaylist(event) {
    event.preventDefault();
    const draft = this._draft;
    const name = draft.name.trim();
    if (!name) return;
    if (name !== draft.originalName && this._playlists.includes(name)
        && !window.confirm(`Replace the saved playlist “${name}”?`)) return;

    const playlist = {
      name,
      type: draft.type,
      list: draft.items.map((item) => draft.type === "time"
        ? { name: item.name, time: item.time || "00:00:00" }
        : { name: item.name, duration: item.duration ?? 60 }),
    };
    if (draft.type === "time" && draft.time_offset !== "") {
      playlist.time_offset = Number(draft.time_offset);
    }
    this._run(async () => {
      await this._update("save_playlist", { playlist });
      this._draft = { ...draft, name, originalName: name };
      this._dirty = false;
      this._notice = "Playlist saved.";
      await this._loadPlaylists();
    });
  }

  _deletePlaylist() {
    const name = this._draft.originalName;
    if (!window.confirm(`Delete playlist “${name}”?`)) return;
    this._run(async () => {
      await this._update("delete_playlist", { name });
      this._closeDraft();
      this._playlists = this._playlists.filter((playlist) => playlist !== name);
      this._notice = "Playlist deleted.";
    });
  }

  _play(operation, fields, notice) {
    this._run(async () => {
      await this._update(operation, fields);
      this._notice = notice;
    });
  }

  _refresh() {
    this._run(async () => {
      if (this._tab === "galleries") {
        await this._loadGalleries();
        return;
      }
      await this._loadPlaylists(true);
      const name = this._draft?.originalName;
      if (!name || this._dirty) return;
      if (this._playlists.includes(name)) {
        const playlist = await this._call("playlists", { name, refresh: true });
        this._editPlaylist(playlist, name);
      } else {
        this._closeDraft();
      }
    });
  }

  render() {
    return html`
      <link rel="stylesheet" href=${stylesheet.href}>
      <header class="page-header">
        <button class="menu" aria-label="Open sidebar" ?hidden=${!this.narrow}
          @click=${() => this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }))}>
          <span aria-hidden="true">☰</span>
        </button>
        <h1>BLOOMIN8</h1>
        ${this._frames.length ? html`
          <div class="frame-picker">
            <label for="frame">Frame</label>
            <select id="frame" @change=${this._switchFrame} ?disabled=${this._busy}>
              ${this._frames.map(({ id, name }) => html`
                <option value=${id} ?selected=${id === this._frameId}>${name}</option>`)}
            </select>
          </div>
        ` : nothing}
      </header>
      <main>
        ${this._frameId ? html`
          <div class="navigation">
            <nav aria-label="Frame library">
              ${["galleries", "playlists"].map((tab) => html`
                <button aria-pressed=${this._tab === tab} ?disabled=${this._busy}
                  @click=${() => this._openTab(tab)}>${tab === "galleries" ? "Galleries" : "Playlists"}</button>`)}
            </nav>
            <wa-button size="small" appearance="outlined" ?disabled=${this._busy}
              @click=${this._refresh}>Refresh</wa-button>
          </div>
        ` : nothing}
        ${this._error ? html`<p class="message error" role="alert">${this._error}</p>` : nothing}
        ${this._notice ? html`<p class="message" role="status">${this._notice}</p>` : nothing}
        ${this._busy ? html`<p class="loading" role="status">Contacting the frame…</p>` : nothing}
        ${this._frameId
          ? this._tab === "galleries" ? this._renderGalleries() : this._renderPlaylists()
          : this._busy || this._error ? nothing : html`<p>No BLOOMIN8 frames are configured.</p>`}
      </main>
    `;
  }

  _renderGalleries() {
    return html`
      <div class="workspace">
        <aside>
          <h2>Galleries</h2>
          <div class="collections">
            ${this._galleries.map((name) => html`
              <button aria-pressed=${name === this._gallery} ?disabled=${this._busy}
                @click=${() => this._run(() => this._openGallery(name))}>${name}</button>`)}
          </div>
          <form class="create" @submit=${this._createGallery}>
            <label for="gallery-name">Gallery name</label>
            <input id="gallery-name" name="name" required ?disabled=${this._busy}>
            <button type="submit" ?disabled=${this._busy}>Create gallery</button>
          </form>
        </aside>
        <section>
          ${this._gallery ? html`
            <div class="section-header">
              <h2>${this._gallery}</h2>
              <wa-button size="small" variant="danger" appearance="plain" ?disabled=${this._busy}
                @click=${this._deleteGallery}>Delete gallery</wa-button>
            </div>
            <form class="upload" @submit=${this._upload}>
              <label for="upload-image">Add an image</label>
              <input id="upload-image" name="image" type="file" accept="image/*" required ?disabled=${this._busy}>
              <button type="submit" ?disabled=${this._busy}>Upload</button>
            </form>
            ${this._renderImages("gallery")}
          ` : html`<p class="empty">Select or create a gallery.</p>`}
        </section>
      </div>
    `;
  }

  _thumbnail(image, label) {
    return image.thumbnail
      ? html`<img src=${image.thumbnail} alt=${label} loading="lazy"
          @load=${(event) => { event.currentTarget.hidden = false; }}
          @error=${(event) => { event.currentTarget.hidden = true; }}>`
      : nothing;
  }

  _renderImages(mode) {
    if (!this._images.length && !this._busy) return html`<p class="empty">This gallery has no images.</p>`;
    return html`
      <div class="image-grid">
        ${this._images.map((image) => html`
          <article class="image">
            <div class="thumbnail">${this._thumbnail(image, "")}</div>
            <p class="filename" title=${image.name}>${image.name}</p>
            <div class="image-actions">
              ${mode === "picker" ? html`
                <wa-button size="small" ?disabled=${this._busy}
                  @click=${() => this._addItem(image)}>Add</wa-button>
              ` : html`
                <wa-button size="small" ?disabled=${this._busy}
                  @click=${() => this._play("show_image", { path: image.path }, "Image sent to the frame.")}>Display</wa-button>
                <wa-button size="small" appearance="plain" variant="danger" ?disabled=${this._busy}
                  @click=${() => this._deleteImage(image)}>Delete</wa-button>
              `}
            </div>
          </article>`)}
      </div>
      ${this._nextPage ? html`
        <wa-button class="load-more" size="small" appearance="outlined" ?disabled=${this._busy}
          @click=${() => this._run(() => this._loadImages(this._nextPage))}>Load more</wa-button>` : nothing}
    `;
  }

  _renderPlaylists() {
    return html`
      <div class="workspace">
        <aside>
          <div class="section-header">
            <h2>Playlists</h2>
            <wa-button size="small" ?disabled=${this._busy}
              @click=${() => { if (this._canLeaveDraft()) this._editPlaylist(); }}>New</wa-button>
          </div>
          <div class="collections">
            ${this._playlists.map((name) => html`
              <button aria-pressed=${name === this._draft?.originalName} ?disabled=${this._busy}
                @click=${() => this._openPlaylist(name)}>${name}</button>`)}
          </div>
        </aside>
        <section>${this._draft ? this._renderEditor() : html`
          <p class="empty">Open a playlist or create one from your frame’s galleries.</p>`}</section>
      </div>
    `;
  }

  _renderEditor() {
    const draft = this._draft;
    const savingCopy = draft.originalName && draft.name.trim() !== draft.originalName;
    return html`
      <div class="section-header playlist-header">
        <h2>${draft.originalName || "New playlist"}</h2>
        ${draft.originalName ? html`
          <div class="actions">
            <wa-button size="small" appearance="outlined" ?disabled=${this._busy}
              @click=${() => this._play("show_playlist", { name: draft.originalName }, "Playlist started.")}>
              ${this._dirty ? "Play saved" : "Play"}
            </wa-button>
            ${this._canAdvance ? html`
              <wa-button size="small" appearance="plain" ?disabled=${this._busy}
                @click=${() => this._play("next", {}, "Advanced to the next image.")}>Next</wa-button>` : nothing}
            <wa-button size="small" appearance="plain" variant="danger" ?disabled=${this._busy}
              @click=${this._deletePlaylist}>Delete</wa-button>
          </div>` : nothing}
      </div>
      <form class="editor" @submit=${this._savePlaylist}>
        <fieldset ?disabled=${this._busy}>
          <div class="settings">
            <label>Playlist name
              <input required .value=${draft.name} @input=${(e) => this._changeDraft({ name: e.target.value })}>
            </label>
            <label>Playback mode
              <select .value=${draft.type} @change=${(e) => this._changeDraft({ type: e.target.value })}>
                <option value="duration">Duration per image</option>
                <option value="time">Time of day</option>
              </select>
            </label>
            ${draft.type === "time" ? html`
              <label>Time offset (seconds)
                <input type="number" step="1" .value=${String(draft.time_offset)}
                  @input=${(e) => this._changeDraft({ time_offset: e.target.value })}>
              </label>` : nothing}
          </div>
          <div class="section-header order-heading">
            <h3>Image order</h3>
            <wa-button size="small" appearance="outlined" ?disabled=${this._busy}
              @click=${this._adding ? () => { this._adding = false; } : this._addImages}>
              ${this._adding ? "Close image picker" : "Add images"}
            </wa-button>
          </div>
          ${draft.items.length ? html`<ol class="playlist-order">
            ${draft.items.map((item, index) => this._renderItem(item, index))}
          </ol>` : html`<p class="empty">Choose images to build this playlist.</p>`}
          <div class="actions save">
            <button type="submit" ?disabled=${!draft.name.trim()}>
              ${savingCopy ? "Save as new playlist" : "Save playlist"}
            </button>
          </div>
        </fieldset>
      </form>
      ${this._adding ? html`
        <div class="picker">
          <div class="section-header">
            <h3>Add images</h3>
            <label>Gallery
              <select ?disabled=${this._busy} @change=${(e) => this._run(() => this._openGallery(e.target.value))}>
                ${this._galleries.map((name) => html`
                  <option value=${name} ?selected=${name === this._gallery}>${name}</option>`)}
              </select>
            </label>
          </div>
          ${this._renderImages("picker")}
        </div>` : nothing}
    `;
  }

  _renderItem(item, index) {
    const filename = typeof item.name === "string"
      ? item.name.split("/").at(-1) || "Unknown image"
      : "Unknown image";
    return html`
      <li class=${this._dropIndex === index ? "drop-target" : ""}
        @dragover=${(e) => this._dragOver(e, index)} @drop=${(e) => this._drop(e, index)}>
        <span class="drag" draggable=${String(!this._busy)} title="Drag to reorder"
          @dragstart=${(e) => this._dragStart(e, index)} @dragend=${this._endDrag} aria-hidden="true">⠿</span>
        <span class="item-preview">${this._thumbnail(item, "")}</span>
        <span class="filename" title=${filename}>${filename}</span>
        ${this._draft.type === "time" ? html`
          <label class="item-setting">Time
            <input required aria-label=${`Time for ${filename}`} .value=${item.time || "00:00:00"}
              @input=${(e) => this._updateItem(index, { time: e.target.value })}>
          </label>` : html`
          <label class="item-setting">Seconds
            <input required type="number" min="0" step="1" aria-label=${`Duration for ${filename}`}
              .value=${String(item.duration ?? 60)}
              @input=${(e) => this._updateItem(index, { duration: e.target.valueAsNumber })}>
          </label>`}
        <div class="order-actions">
          <button type="button" aria-label=${`Move ${filename} up`} title="Move up" ?disabled=${index === 0}
            @click=${() => this._moveItem(index, index - 1)}>↑</button>
          <button type="button" aria-label=${`Move ${filename} down`} title="Move down"
            ?disabled=${index === this._draft.items.length - 1}
            @click=${() => this._moveItem(index, index + 1)}>↓</button>
          <button type="button" aria-label=${`Remove ${filename}`} title="Remove"
            @click=${() => this._changeDraft({ items: this._draft.items.filter((_, i) => i !== index) })}>×</button>
        </div>
      </li>`;
  }
}

customElements.define("bloomin8-library-panel", Bloomin8LibraryPanel);
