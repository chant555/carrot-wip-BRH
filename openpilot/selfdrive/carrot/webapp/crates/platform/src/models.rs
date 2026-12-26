//! The launcher owns boot-selection.json. Serialize next-boot preferences and
//! offroad cache maintenance with the same flock as big_model_catalog.py.
mod catalog;
pub mod egpu;
pub mod jetlink;
mod retire;

use self::catalog::{Entry, MAX_MODEL_SIZE, Manifest, valid_id, valid_sha};
use crate::{Directory, READ, ReadError, lock_exclusive, transfer::Staged};
use rustix::fs::{Mode, OFlags, openat};
use rustix::time::{ClockId, clock_gettime};
use serde::{Deserialize, de::DeserializeOwned};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    fs::File,
    io::Write,
    path::{Path, PathBuf},
    time::Duration,
};

include!(concat!(env!("OUT_DIR"), "/model_choices.rs"));

const EXTERNAL_FILE: &str = "selection.json";
const INTERNAL_FILE: &str = "internal-selection.json";

/// An unknown selection runs the default, as in big_model_catalog.py.
pub(crate) fn internal_name(id: &str) -> &'static str {
    let find = |id| INTERNAL.iter().find(|(key, _)| *key == id);
    find(id)
        .or_else(|| find(FALLBACK_INTERNAL))
        .map_or(FALLBACK_INTERNAL, |(_, name)| name)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ModelError {
    Conflict,
    Invalid,
    Read(ReadError),
}

impl From<ReadError> for ModelError {
    fn from(error: ReadError) -> Self {
        Self::Read(error)
    }
}

#[derive(Debug, Clone)]
pub struct ModelFiles {
    root: PathBuf,
    models: PathBuf,
    catalog: PathBuf,
}

#[derive(Debug, Clone)]
pub struct Library {
    pub external: Group,
    pub internal: Group,
    pub jetson_fresh: bool,
    pub internal_failed: bool,
    pub internal_default: String,
    pub internal_follow_branch: bool,
}

#[derive(Debug, Clone)]
pub struct Group {
    pub current: Option<String>,
    pub pending: String,
    pub options: Vec<Choice>,
}

#[derive(Debug, Clone)]
pub struct Choice {
    pub id: String,
    pub name: String,
    pub noo: bool,
    pub jetson_only: bool,
    pub size: Option<u64>,
    /// Only the expected regular file and length. Delivery verifies its hash.
    pub downloaded: bool,
    pub partial_bytes: u64,
    pub jetson_bytes: Option<u64>,
}

fn monotonic() -> f64 {
    let now = clock_gettime(ClockId::Monotonic);
    now.tv_sec as f64 + now.tv_nsec as f64 / 1e9
}

fn json<T: DeserializeOwned>(dir: &Directory, name: &str, limit: u64) -> Result<T, ReadError> {
    serde_json::from_slice(&dir.read(name, limit)?).map_err(|_| ReadError::Malformed)
}

#[derive(Deserialize)]
struct Inventory {
    boot: String,
    updated: f64,
    models: BTreeMap<String, u64>,
}

fn pending(
    storage: Option<&Directory>,
    name: &str,
    default: &str,
    available: impl Fn(&str) -> bool,
) -> Result<String, ReadError> {
    let value = match storage.map(|dir| json::<Value>(dir, name, 64 * 1024)) {
        Some(Ok(value)) => value,
        None | Some(Err(ReadError::MissingFile | ReadError::Malformed)) => Value::Null,
        Some(Err(error)) => return Err(error),
    };
    Ok(value["selected"]
        .as_str()
        .filter(|id| available(id))
        .unwrap_or(default)
        .to_owned())
}

fn lock_file(dir: &Directory, name: &str) -> Result<File, ReadError> {
    let file = File::from(openat(
        &dir.0,
        name,
        READ | OFlags::CREATE,
        Mode::RUSR | Mode::WUSR,
    )?);
    if !file.metadata()?.is_file() {
        return Err(ReadError::InvalidPath);
    }
    Ok(file)
}

fn lock_at(dir: &Directory) -> Result<File, ReadError> {
    let file = lock_file(dir, ".library.lock")?;
    lock_exclusive(&file, Duration::from_millis(500))?;
    Ok(file)
}

impl ModelFiles {
    pub fn new(root: &Path, models: &Path, catalog: &Path) -> Self {
        Self {
            root: root.into(),
            models: models.into(),
            catalog: catalog.into(),
        }
    }

    fn catalog(&self) -> Result<BTreeMap<String, Entry>, ReadError> {
        catalog::load(&Directory::open(&self.catalog)?)
    }

    pub(super) fn boot_id(&self) -> Result<String, ReadError> {
        let mut dir = Directory::open(&self.root)?;
        for component in ["proc", "sys", "kernel", "random"] {
            dir = dir.child(Path::new(component))?;
        }
        let bytes = dir.read("boot_id", 128)?;
        let id = std::str::from_utf8(&bytes)
            .map_err(|_| ReadError::Malformed)?
            .trim();
        if !valid_id(id) {
            return Err(ReadError::Malformed);
        }
        Ok(id.to_owned())
    }

    // The running server may outlive a branch switch. Read the installed
    // catalog each time, without executing code or guessing from a branch name.
    fn branch_default(&self) -> Result<&'static str, ReadError> {
        let path = self.root.join("data/openpilot/openpilot/common");
        if !path.exists() && self.root != Path::new("/") {
            return Ok(BUILD_DEFAULT);
        }
        let bytes = Directory::open(&path)?.read("big_model_catalog.py", 256 * 1024)?;
        let source = std::str::from_utf8(&bytes).map_err(|_| ReadError::Malformed)?;
        let mut values = source
            .lines()
            .filter_map(|s| s.strip_prefix("DEFAULT_INTERNAL = "));
        let value = values.next().ok_or(ReadError::Malformed)?;
        if values.next().is_some() {
            return Err(ReadError::Malformed);
        }
        INTERNAL
            .iter()
            .find(|(id, _)| value == format!("'{id}'") || value == format!("\"{id}\""))
            .map(|(id, _)| *id)
            .ok_or(ReadError::Malformed)
    }

    pub fn library(&self) -> Result<Library, ReadError> {
        let storage = match Directory::open(&self.models) {
            Ok(dir) => Some(dir),
            Err(ReadError::MissingFile) => None,
            Err(error) => return Err(error),
        };
        self.snapshot(storage.as_ref())
    }

    fn snapshot(&self, storage: Option<&Directory>) -> Result<Library, ReadError> {
        let dir = Directory::open(&self.catalog)?;
        let entries = catalog::load(&dir)?;
        let boot_id = self.boot_id().ok();
        let boot = storage
            .and_then(|s| json::<Value>(s, "boot-selection.json", 64 * 1024).ok())
            .filter(|b| boot_id.is_some() && b["boot"].as_str() == boot_id.as_deref())
            .unwrap_or(Value::Null);
        let inventory = storage
            .and_then(|s| json::<Inventory>(s, "jetson-library.json", 64 * 1024).ok())
            .filter(|host| {
                Some(&host.boot) == boot_id.as_ref()
                    && host.updated >= 0.0
                    && (0.0..30.0).contains(&(monotonic() - host.updated))
            });
        // A model retired since boot can still be frozen for this boot.
        let current = boot["selected"]
            .as_str()
            .filter(|id| entries.contains_key(*id))
            .map(str::to_owned);
        let mut options = Vec::new();
        for (id, entry) in entries {
            if !entry.retired {
                options.push(entry.choice(id, &dir, storage, inventory.as_ref())?);
            }
        }
        options.sort_by_key(|choice| choice.id != DEFAULT_EXTERNAL);
        let external = Group {
            current,
            pending: pending(storage, EXTERNAL_FILE, DEFAULT_EXTERNAL, |id| {
                options.iter().any(|choice| choice.id == id)
            })?,
            options,
        };
        let options: Vec<_> = INTERNAL
            .iter()
            .map(|&(id, name)| Choice {
                id: id.into(),
                name: name.into(),
                noo: INTERNAL_NOO.contains(&id),
                jetson_only: false,
                size: None,
                downloaded: false,
                partial_bytes: 0,
                jetson_bytes: None,
            })
            .collect();
        let default = self.branch_default()?;
        let selected = pending(storage, INTERNAL_FILE, "", |id| {
            options.iter().any(|choice| choice.id == id)
        })?;
        let follow = selected.is_empty();
        let internal = Group {
            current: boot["internal"]
                .as_str()
                .filter(|&id| options.iter().any(|choice| choice.id == id))
                .map(str::to_owned),
            pending: if follow { default.into() } else { selected },
            options,
        };
        Ok(Library {
            internal_default: default.into(),
            internal_follow_branch: follow,
            external,
            internal,
            jetson_fresh: inventory.is_some(),
            internal_failed: boot["internal_failed"] == true,
        })
    }

    pub fn select(&self, internal: bool, id: &str, expected: &str) -> Result<Library, ModelError> {
        let storage = Directory::open(&self.models)?;
        let _lock = lock_at(&storage)?;
        let mut before = self.snapshot(Some(&storage))?;
        let (name, group) = if internal {
            (INTERNAL_FILE, &before.internal)
        } else {
            (EXTERNAL_FILE, &before.external)
        };
        let follow = internal && id == "branch-default";
        if !follow && !group.options.iter().any(|choice| choice.id == id) {
            return Err(ModelError::Invalid);
        }
        let expected_value = if internal && before.internal_follow_branch {
            format!("branch-default:{}", before.internal_default)
        } else {
            group.pending.clone()
        };
        if expected_value != expected {
            return Err(ModelError::Conflict);
        }
        let value = if follow {
            serde_json::json!({})
        } else {
            serde_json::json!({"selected":id})
        };
        write_selection(&storage, name, &value)?;
        if json::<Value>(&storage, name, 64 * 1024)? != value {
            return Err(ModelError::Conflict);
        }
        // A verified write is durable even when a subsequent library scan fails.
        before.internal_follow_branch = if internal {
            follow
        } else {
            before.internal_follow_branch
        };
        let mut after = before;
        if internal {
            after.internal.pending = if follow {
                after.internal_default.clone()
            } else {
                id.into()
            };
        } else {
            after.external.pending = id.into();
        }
        Ok(after)
    }
}

fn write_selection(storage: &Directory, name: &str, value: &Value) -> Result<(), ReadError> {
    let mut staged = Staged::new(storage, name)?;
    writeln!(staged.file, "{}", value)?;
    staged.file.sync_all()?;
    staged.publish(true)?;
    Ok(())
}
