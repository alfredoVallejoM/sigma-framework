use super::{Arguments, Response, owned, size, word};
use crate::status::{self, ARGUMENT, FfiResult};
use sigma_core::{
    crypto::primitives,
    spec::{
        codec, encoding,
        ids::{AlgorithmId, DomainId},
        transcript::encode_transcript,
    },
};
use subtle::ConstantTimeEq;

pub(super) fn execute(operation: u32, a: &Arguments<'_>) -> FfiResult<Response> {
    let core = |value: sigma_core::Result<Vec<u8>>| value.map(Response::blob).map_err(status::core);
    match operation {
        1 => {
            a.exact(2, 0)?;
            core(encoding::encode_uint(a.scalars[0], size(a.scalars[1])?))
        }
        2 => {
            a.exact(1, 1)?;
            Ok(Response::scalar(
                encoding::decode_uint(a.blobs[0], size(a.scalars[0])?).map_err(status::core)?,
            ))
        }
        3 => {
            a.exact(a.scalars.len(), 0)?;
            core(encoding::encode_u16_sequence(
                &a.scalars
                    .iter()
                    .map(|value| word(*value))
                    .collect::<FfiResult<Vec<_>>>()?,
            ))
        }
        4 => {
            a.exact(0, 1)?;
            Ok(Response::new(
                encoding::decode_u16_sequence(a.blobs[0])
                    .map_err(status::core)?
                    .into_iter()
                    .map(u64::from)
                    .collect(),
                Vec::new(),
            ))
        }
        5 => core(encoding::encode_tlv(&a.fields(0, 0)?)),
        6 => {
            a.exact(a.scalars.len(), 1)?;
            let allowed = a
                .scalars
                .iter()
                .map(|value| word(*value))
                .collect::<FfiResult<Vec<_>>>()?;
            let fields = encoding::decode_tlv(a.blobs[0], &allowed).map_err(status::core)?;
            Ok(Response::new(
                fields.keys().map(|value| u64::from(*value)).collect(),
                fields
                    .values()
                    .map(|value| owned(value))
                    .collect::<FfiResult<_>>()?,
            ))
        }
        7 => {
            a.exact(1, 1)?;
            core(encoding::encode_tlv_field(word(a.scalars[0])?, a.blobs[0]))
        }
        8 => {
            a.exact(1, 0)?;
            Ok(Response::blob(encoding::domain_tag(word(a.scalars[0])?)))
        }
        9 => {
            if a.blobs.is_empty() {
                return Err(ARGUMENT);
            }
            core(codec::encode_record(a.blobs[0], &a.fields(0, 1)?))
        }
        10 => {
            if a.scalars.len() < 2 {
                return Err(ARGUMENT);
            }
            a.exact(a.scalars.len(), 2)?;
            let allowed_count = size(a.scalars[0])?;
            let tags = a.scalars[2..]
                .iter()
                .map(|value| word(*value))
                .collect::<FfiResult<Vec<_>>>()?;
            if allowed_count > tags.len() {
                return Err(ARGUMENT);
            }
            let (allowed, required) = tags.split_at(allowed_count);
            let required = if a.scalars[1] == u64::MAX {
                if !required.is_empty() {
                    return Err(ARGUMENT);
                }
                None
            } else {
                if size(a.scalars[1])? != required.len() {
                    return Err(ARGUMENT);
                }
                Some(required)
            };
            let fields = codec::decode_record(a.blobs[0], a.blobs[1], allowed, required)
                .map_err(status::core)?;
            Ok(Response::new(
                fields.keys().map(|value| u64::from(*value)).collect(),
                fields
                    .values()
                    .map(|value| owned(value))
                    .collect::<FfiResult<_>>()?,
            ))
        }
        11 => {
            if a.blobs.len() < 2 {
                return Err(ARGUMENT);
            }
            codec::validate_record_prefix(a.blobs[0], a.blobs[1], &a.fields(0, 2)?)
                .map_err(status::core)?;
            Ok(Response::new(Vec::new(), Vec::new()))
        }
        12 => {
            a.exact(0, a.blobs.len())?;
            core(codec::encode_bytes_sequence(&a.blobs))
        }
        13 => {
            a.exact(0, 1)?;
            Ok(Response::new(
                Vec::new(),
                codec::decode_bytes_sequence(a.blobs[0])
                    .map_err(status::core)?
                    .into_iter()
                    .map(owned)
                    .collect::<FfiResult<_>>()?,
            ))
        }
        14 => {
            a.exact(1, 0)?;
            let domain = DomainId::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            Ok(Response::blob(primitives::domain_tag(domain).to_vec()))
        }
        15 => {
            a.exact(2, 1)?;
            let algorithm = AlgorithmId::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            let domain = DomainId::try_from(word(a.scalars[1])?).map_err(|_| ARGUMENT)?;
            core(primitives::hash_bytes(algorithm, domain, a.blobs[0]).map(|value| value.to_vec()))
        }
        16 => {
            if a.scalars.is_empty() {
                return Err(ARGUMENT);
            }
            let domain = DomainId::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            core(encode_transcript(domain, a.fields(1, 0)?))
        }
        17 => {
            a.exact(0, 2)?;
            Ok(Response::scalar(u64::from(bool::from(
                a.blobs[0].ct_eq(a.blobs[1]),
            ))))
        }
        _ => Err(ARGUMENT),
    }
}
