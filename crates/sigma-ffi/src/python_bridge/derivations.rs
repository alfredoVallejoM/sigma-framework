use super::{Arguments, Response, values::Project, word};
use crate::status::{self, ARGUMENT, FfiResult};
use sigma_core::{
    Context,
    binding::{
        derive_length_signature, derive_trajectory_parameters,
        history::{HistoryCommitment, RoundBinding, history_seed, history_step},
        types::{CardinalityDescriptor, PersistentBinding},
    },
    layout::{
        LayoutPlan, derive_layout,
        history::{
            HistoryLayoutPlan, derive_history_layout, history_placed_length, place_round_binding,
        },
        place_binding, placed_binding_length,
    },
    spec::ids::LayoutKind,
};

pub(super) fn execute(operation: u32, a: &Arguments<'_>) -> FfiResult<Response> {
    macro_rules! parse {
        ($type:ty, $index:expr) => {
            <$type>::from_bytes(a.blobs[$index]).map_err(status::core)?
        };
    }
    match operation {
        200 => {
            a.exact(0, 2)?;
            derive_length_signature(&parse!(Context, 0), &parse!(CardinalityDescriptor, 1))
                .and_then(|value| value.project())
                .map_err(status::core)
        }
        201 => {
            a.exact(0, 2)?;
            derive_trajectory_parameters(&parse!(Context, 0), &parse!(PersistentBinding, 1))
                .and_then(|value| value.project())
                .map_err(status::core)
        }
        202 => {
            a.exact(0, 2)?;
            history_seed(&parse!(Context, 0), &parse!(PersistentBinding, 1))
                .and_then(|value| value.project())
                .map_err(status::core)
        }
        203 => {
            a.exact(1, 4)?;
            history_step(
                &parse!(Context, 0),
                &parse!(PersistentBinding, 1),
                &parse!(HistoryCommitment, 2),
                a.scalars[0],
                a.blobs[3],
            )
            .and_then(|value| value.project())
            .map_err(status::core)
        }
        204 => {
            a.exact(3, 2)?;
            let kind = LayoutKind::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            derive_layout(
                &parse!(Context, 0),
                &parse!(PersistentBinding, 1),
                kind,
                a.scalars[1],
                a.scalars[2],
            )
            .and_then(|value| value.project())
            .map_err(status::core)
        }
        205 => {
            a.exact(2, 2)?;
            derive_history_layout(
                &parse!(Context, 0),
                &parse!(RoundBinding, 1),
                a.scalars[0],
                a.scalars[1],
            )
            .and_then(|value| value.project())
            .map_err(status::core)
        }
        206 => {
            a.exact(0, 2)?;
            placed_binding_length(&parse!(PersistentBinding, 0), &parse!(LayoutPlan, 1))
                .map(Response::scalar)
                .map_err(status::core)
        }
        207 => {
            a.exact(0, 2)?;
            history_placed_length(&parse!(RoundBinding, 0), &parse!(HistoryLayoutPlan, 1))
                .map(Response::scalar)
                .map_err(status::core)
        }
        208 => {
            a.exact(0, 3)?;
            place_binding(
                a.blobs[0],
                &parse!(PersistentBinding, 1),
                &parse!(LayoutPlan, 2),
            )
            .map(Response::blob)
            .map_err(status::core)
        }
        209 => {
            a.exact(0, 3)?;
            place_round_binding(
                a.blobs[0],
                &parse!(RoundBinding, 1),
                &parse!(HistoryLayoutPlan, 2),
            )
            .map(Response::blob)
            .map_err(status::core)
        }
        210 => {
            a.exact(2, 1)?;
            let (magic, domain) = match a.scalars[0] {
                1 => (b"SIGMA3BF", sigma_core::spec::ids::DomainId::BindingField),
                2 => (
                    b"SIG3HFLD",
                    sigma_core::spec::ids::DomainId::HistoryBindingField,
                ),
                _ => return Err(ARGUMENT),
            };
            sigma_core::layout::encode_field_record(magic, domain, word(a.scalars[1])?, a.blobs[0])
                .map(Response::blob)
                .map_err(status::core)
        }
        _ => Err(ARGUMENT),
    }
}
