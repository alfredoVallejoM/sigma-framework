//! Private, bounded native-worker protocol. It is not a public wire format.

use std::io::{self, Read, Write};

use crate::{
    Error, Result,
    crypto::primitives::{HashAccumulator, domain_tag},
    instrumentation::{OracleInput, PrimitiveCount, capture_oracle_inputs, count_primitives},
    spec::ids::{AlgorithmId, DomainId},
    version::{BUILD_ID, PACKAGE_VERSION, REFERENCE_COMMIT},
};

use super::branches::{DeepBranchResult, DeepBranchTask};

pub const PROTOCOL_VERSION: u16 = 1;
pub const MAX_WORKER_BLOCK: usize = 1 << 20;
const MAX_PACKET: usize = MAX_WORKER_BLOCK + 32;
const MAGIC: &[u8; 8] = b"SIGMAWK1";

#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct ObservationRequest {
    pub counters: bool,
    pub capture_budget: Option<usize>,
}

#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub(crate) struct TaskObservations {
    pub compatibility: Vec<PrimitiveCount>,
    pub physical: Vec<PrimitiveCount>,
    pub inputs: Vec<OracleInput>,
}

#[derive(Clone, Debug)]
pub(crate) struct WorkerRequest {
    pub request: u64,
    pub round: u64,
    pub task: DeepBranchTask,
    pub observations: ObservationRequest,
}

#[derive(Debug)]
pub(crate) struct WorkerResponse {
    pub request: u64,
    pub round: u64,
    pub position: u16,
    pub algorithm: AlgorithmId,
    pub domain: DomainId,
    pub result: Result<DeepBranchResult>,
    pub observations: TaskObservations,
}

pub(crate) fn evaluate_request(
    request: &WorkerRequest,
    cancellation: &crate::rounds::control::CancellationToken,
) -> WorkerResponse {
    let counter = request.observations.counters.then(count_primitives);
    let capture = request
        .observations
        .capture_budget
        .map(capture_oracle_inputs);
    let result = (|| {
        cancellation.raise_if_cancelled()?;
        let mut accumulator =
            HashAccumulator::new(request.task.algorithm(), request.task.domain())?;
        for chunk in request.task.frame().chunks(1 << 16) {
            cancellation.raise_if_cancelled()?;
            accumulator.update(chunk)?;
        }
        cancellation.raise_if_cancelled()?;
        let value = accumulator.digest()?;
        DeepBranchResult::new(request.task.position(), value.to_vec())
    })();
    let observations = if result.is_ok() {
        TaskObservations {
            compatibility: counter
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.counts()),
            physical: counter
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.physical_counts()),
            inputs: capture
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.take_records()),
        }
    } else {
        TaskObservations::default()
    };
    WorkerResponse {
        request: request.request,
        round: request.round,
        position: request.task.position(),
        algorithm: request.task.algorithm(),
        domain: request.task.domain(),
        result,
        observations,
    }
}

pub(crate) fn validate_response(request: &WorkerRequest, response: &WorkerResponse) -> Result<()> {
    if response.request != request.request
        || response.round != request.round
        || response.position != request.task.position()
        || response.algorithm != request.task.algorithm()
        || response.domain != request.task.domain()
    {
        return Err(Error::InvalidState(
            "worker response does not belong to request",
        ));
    }
    if let Ok(result) = &response.result {
        if result.position() != request.task.position() || result.value().len() != 64 {
            return Err(Error::InvalidState("worker returned invalid branch result"));
        }
        let expected = PrimitiveCount {
            algorithm: request.task.algorithm(),
            domain: request.task.domain(),
            calls: 1,
            input_bytes: (request.task.frame().len() + 10) as u64,
            output_bytes: 64,
        };
        let counts: &[PrimitiveCount] = if request.observations.counters {
            std::slice::from_ref(&expected)
        } else {
            &[]
        };
        if response.observations.compatibility != counts || response.observations.physical != counts
        {
            return Err(Error::InvalidState(
                "worker returned invalid primitive observations",
            ));
        }
        let inputs = &response.observations.inputs;
        if request.observations.capture_budget.is_some() {
            if inputs.len() != 1
                || inputs[0].algorithm != request.task.algorithm()
                || inputs[0].data.len() != request.task.frame().len() + 10
                || inputs[0].data[..10] != domain_tag(request.task.domain())
                || inputs[0].data[10..] != *request.task.frame()
            {
                return Err(Error::InvalidState(
                    "worker returned invalid captured input",
                ));
            }
        } else if !inputs.is_empty() {
            return Err(Error::InvalidState(
                "worker returned unsolicited captured input",
            ));
        }
    } else if !response.observations.compatibility.is_empty()
        || !response.observations.physical.is_empty()
        || !response.observations.inputs.is_empty()
    {
        return Err(Error::InvalidState(
            "failed worker returned partial observations",
        ));
    }
    Ok(())
}

struct Encoder(Vec<u8>);
impl Encoder {
    fn new(kind: u8) -> Self {
        Self(vec![kind])
    }
    fn u8(&mut self, value: u8) {
        self.0.push(value);
    }
    fn u16(&mut self, value: u16) {
        self.0.extend_from_slice(&value.to_be_bytes());
    }
    fn u64(&mut self, value: u64) {
        self.0.extend_from_slice(&value.to_be_bytes());
    }
    fn bytes(&mut self, value: &[u8]) -> Result<()> {
        let length = u32::try_from(value.len())
            .map_err(|_| Error::LimitExceeded("worker field too large"))?;
        self.0.extend_from_slice(&length.to_be_bytes());
        self.0.extend_from_slice(value);
        Ok(())
    }
    fn counts(&mut self, counts: &[PrimitiveCount]) -> Result<()> {
        if counts.len() > 1 {
            return Err(Error::InvalidState("invalid worker counter set"));
        }
        self.u8(counts.len() as u8);
        for item in counts {
            self.u16(item.algorithm.into());
            self.u16(item.domain.into());
            self.u64(item.calls);
            self.u64(item.input_bytes);
            self.u64(item.output_bytes);
        }
        Ok(())
    }
}

struct Decoder<'a> {
    data: &'a [u8],
    offset: usize,
}
impl<'a> Decoder<'a> {
    fn new(data: &'a [u8], kind: u8) -> Result<Self> {
        if data.first() != Some(&kind) {
            return Err(Error::Decode("unexpected worker packet kind"));
        }
        Ok(Self { data, offset: 1 })
    }
    fn take(&mut self, length: usize) -> Result<&'a [u8]> {
        let end = self
            .offset
            .checked_add(length)
            .filter(|&end| end <= self.data.len())
            .ok_or(Error::Decode("truncated worker packet"))?;
        let part = &self.data[self.offset..end];
        self.offset = end;
        Ok(part)
    }
    fn u8(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }
    fn u16(&mut self) -> Result<u16> {
        Ok(u16::from_be_bytes(
            self.take(2)?.try_into().expect("two bytes"),
        ))
    }
    fn u64(&mut self) -> Result<u64> {
        Ok(u64::from_be_bytes(
            self.take(8)?.try_into().expect("eight bytes"),
        ))
    }
    fn bytes(&mut self, maximum: usize) -> Result<&'a [u8]> {
        let length = u32::from_be_bytes(self.take(4)?.try_into().expect("four bytes")) as usize;
        if length > maximum {
            return Err(Error::Decode("worker field exceeds protocol limit"));
        }
        self.take(length)
    }
    fn counts(&mut self) -> Result<Vec<PrimitiveCount>> {
        let count = self.u8()?;
        if count > 1 {
            return Err(Error::Decode("invalid worker counter count"));
        }
        (0..count)
            .map(|_| {
                Ok(PrimitiveCount {
                    algorithm: AlgorithmId::try_from(self.u16()?)?,
                    domain: DomainId::try_from(self.u16()?)?,
                    calls: self.u64()?,
                    input_bytes: self.u64()?,
                    output_bytes: self.u64()?,
                })
            })
            .collect()
    }
    fn finish(self) -> Result<()> {
        if self.offset != self.data.len() {
            return Err(Error::Decode("trailing worker packet bytes"));
        }
        Ok(())
    }
}

fn write_packet(writer: &mut impl Write, data: &[u8]) -> Result<()> {
    if data.is_empty() || data.len() > MAX_PACKET {
        return Err(Error::Decode("worker packet exceeds protocol limit"));
    }
    writer.write_all(&(data.len() as u32).to_be_bytes())?;
    writer.write_all(data)?;
    writer.flush()?;
    Ok(())
}

fn read_packet(reader: &mut impl Read) -> Result<Option<Vec<u8>>> {
    let mut length = [0; 4];
    loop {
        match reader.read(&mut length[..1]) {
            Ok(0) => return Ok(None),
            Ok(_) => break,
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error.into()),
        }
    }
    reader.read_exact(&mut length[1..])?;
    let length = u32::from_be_bytes(length) as usize;
    if length == 0 || length > MAX_PACKET {
        return Err(Error::Decode("worker packet exceeds protocol limit"));
    }
    let mut packet = vec![0; length];
    reader.read_exact(&mut packet)?;
    Ok(Some(packet))
}

pub(crate) fn write_handshake(writer: &mut impl Write) -> Result<()> {
    let mut packet = Encoder::new(1);
    packet.bytes(MAGIC)?;
    packet.u16(PROTOCOL_VERSION);
    packet.bytes(PACKAGE_VERSION.as_bytes())?;
    packet.bytes(REFERENCE_COMMIT.as_bytes())?;
    packet.bytes(BUILD_ID.as_bytes())?;
    write_packet(writer, &packet.0)
}

pub(crate) fn read_handshake(reader: &mut impl Read) -> Result<()> {
    let packet =
        read_packet(reader)?.ok_or(Error::InvalidState("worker exited before handshake"))?;
    let mut input = Decoder::new(&packet, 1)?;
    if input.bytes(8)? != MAGIC
        || input.u16()? != PROTOCOL_VERSION
        || input.bytes(128)? != PACKAGE_VERSION.as_bytes()
        || input.bytes(40)? != REFERENCE_COMMIT.as_bytes()
        || input.bytes(64)? != BUILD_ID.as_bytes()
    {
        return Err(Error::InvalidState(
            "worker build or protocol identity mismatch",
        ));
    }
    input.finish()
}

fn write_chunks(writer: &mut impl Write, kind: u8, data: &[u8]) -> Result<()> {
    for (index, chunk) in data.chunks(MAX_WORKER_BLOCK).enumerate() {
        let mut packet = Encoder::new(kind);
        packet.u64((index as u64) * (MAX_WORKER_BLOCK as u64));
        packet.bytes(chunk)?;
        write_packet(writer, &packet.0)?;
    }
    Ok(())
}

fn read_chunks(
    reader: &mut impl Read,
    kind: u8,
    length: u64,
    mut consume: impl FnMut(&[u8]) -> Result<()>,
) -> Result<()> {
    let mut offset = 0u64;
    while offset < length {
        let packet =
            read_packet(reader)?.ok_or(Error::InvalidState("worker exited during data stream"))?;
        let mut input = Decoder::new(&packet, kind)?;
        if input.u64()? != offset {
            return Err(Error::Decode("invalid worker stream offset"));
        }
        let chunk = input.bytes(MAX_WORKER_BLOCK)?;
        if chunk.is_empty() || chunk.len() as u64 > length - offset {
            return Err(Error::Decode("invalid worker stream length"));
        }
        input.finish()?;
        consume(chunk)?;
        offset += chunk.len() as u64;
    }
    Ok(())
}

pub(crate) fn write_request(writer: &mut impl Write, request: &WorkerRequest) -> Result<()> {
    let mut packet = Encoder::new(2);
    packet.u64(request.request);
    packet.u64(request.round);
    packet.u16(request.task.position());
    packet.u16(request.task.algorithm().into());
    packet.u16(request.task.domain().into());
    packet.u8(u8::from(request.observations.counters));
    packet.u8(u8::from(request.observations.capture_budget.is_some()));
    packet.u64(request.observations.capture_budget.unwrap_or(0) as u64);
    packet.u64(request.task.frame().len() as u64);
    write_packet(writer, &packet.0)?;
    write_chunks(writer, 4, request.task.frame())
}

fn read_evaluate_request(reader: &mut impl Read) -> Result<Option<WorkerResponse>> {
    let Some(packet) = read_packet(reader)? else {
        return Ok(None);
    };
    let mut input = Decoder::new(&packet, 2)?;
    let request = input.u64()?;
    let round = input.u64()?;
    let position = input.u16()?;
    let algorithm = AlgorithmId::try_from(input.u16()?)?;
    let domain = DomainId::try_from(input.u16()?)?;
    let counters = input.u8()?;
    let capture = input.u8()?;
    let budget = input.u64()?;
    let length = input.u64()?;
    input.finish()?;
    let maximum_capture = length
        .checked_add(10)
        .ok_or(Error::LimitExceeded("worker input length overflow"))?;
    if length == 0
        || counters > 1
        || capture > 1
        || budget > maximum_capture
        || (capture == 0 && budget != 0)
    {
        return Err(Error::Decode("invalid worker observation request"));
    }
    let budget = usize::try_from(budget)
        .map_err(|_| Error::LimitExceeded("worker capture budget does not fit memory"))?;
    let counter = (counters == 1).then(count_primitives);
    let capture = (capture == 1).then(|| capture_oracle_inputs(budget));
    let mut accumulator = HashAccumulator::new(algorithm, domain);
    // Drain a complete request even when its explicit capture quota fails.
    read_chunks(reader, 4, length, |chunk| {
        if let Ok(hash) = &mut accumulator
            && let Err(error) = hash.update(chunk)
        {
            accumulator = Err(error);
        }
        Ok(())
    })?;
    let result = accumulator
        .and_then(|mut hash| hash.digest())
        .and_then(|value| DeepBranchResult::new(position, value.to_vec()));
    let observations = if result.is_ok() {
        TaskObservations {
            compatibility: counter
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.counts()),
            physical: counter
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.physical_counts()),
            inputs: capture
                .as_ref()
                .map_or_else(Vec::new, |scope| scope.take_records()),
        }
    } else {
        TaskObservations::default()
    };
    Ok(Some(WorkerResponse {
        request,
        round,
        position,
        algorithm,
        domain,
        result,
        observations,
    }))
}

fn write_response(writer: &mut impl Write, response: &WorkerResponse) -> Result<()> {
    let mut packet = Encoder::new(3);
    packet.u64(response.request);
    packet.u64(response.round);
    packet.u16(response.position);
    packet.u16(response.algorithm.into());
    packet.u16(response.domain.into());
    match &response.result {
        Ok(result) => {
            packet.u8(0);
            packet.bytes(result.value())?;
        }
        Err(Error::LimitExceeded(_)) => packet.u8(1),
        Err(_) => packet.u8(2),
    }
    packet.counts(&response.observations.compatibility)?;
    packet.counts(&response.observations.physical)?;
    if response.observations.inputs.len() > 1 {
        return Err(Error::InvalidState("invalid worker input set"));
    }
    packet.u8(response.observations.inputs.len() as u8);
    for item in &response.observations.inputs {
        packet.u16(item.algorithm.into());
        packet.u64(item.data.len() as u64);
    }
    write_packet(writer, &packet.0)?;
    for item in &response.observations.inputs {
        write_chunks(writer, 5, &item.data)?;
    }
    Ok(())
}

pub(crate) fn read_response(
    reader: &mut impl Read,
    expected: &WorkerRequest,
) -> Result<WorkerResponse> {
    let packet =
        read_packet(reader)?.ok_or(Error::InvalidState("worker exited before response"))?;
    let mut input = Decoder::new(&packet, 3)?;
    let request = input.u64()?;
    let round = input.u64()?;
    let position = input.u16()?;
    let algorithm = AlgorithmId::try_from(input.u16()?)?;
    let domain = DomainId::try_from(input.u16()?)?;
    if request != expected.request
        || round != expected.round
        || position != expected.task.position()
        || algorithm != expected.task.algorithm()
        || domain != expected.task.domain()
    {
        return Err(Error::InvalidState(
            "worker response does not belong to request",
        ));
    }
    let result = match input.u8()? {
        0 => DeepBranchResult::new(position, input.bytes(64)?.to_vec()),
        1 => Err(Error::LimitExceeded("native worker resource limit")),
        2 => Err(Error::InvalidState("native worker execution failed")),
        _ => return Err(Error::Decode("unknown native worker result status")),
    };
    let compatibility = input.counts()?;
    let physical = input.counts()?;
    let count = input.u8()?;
    if count > 1
        || (count != 0 && (expected.observations.capture_budget.is_none() || result.is_err()))
    {
        return Err(Error::Decode("unsolicited worker captured input"));
    }
    let descriptor = if count == 1 {
        let algorithm = AlgorithmId::try_from(input.u16()?)?;
        let length = usize::try_from(input.u64()?)
            .map_err(|_| Error::Decode("invalid worker capture length"))?;
        if length > expected.observations.capture_budget.unwrap_or(0)
            || length
                != expected
                    .task
                    .frame()
                    .len()
                    .checked_add(10)
                    .ok_or(Error::Decode("invalid worker capture length"))?
        {
            return Err(Error::Decode("worker capture exceeds reserved budget"));
        }
        Some((algorithm, length))
    } else {
        None
    };
    input.finish()?;
    let mut inputs = Vec::new();
    if let Some((algorithm, length)) = descriptor {
        let mut data = Vec::new();
        data.try_reserve_exact(length)
            .map_err(|_| Error::LimitExceeded("worker capture allocation failed"))?;
        read_chunks(reader, 5, length as u64, |chunk| {
            data.extend_from_slice(chunk);
            Ok(())
        })?;
        inputs.push(OracleInput { algorithm, data });
    }
    let response = WorkerResponse {
        request,
        round,
        position,
        algorithm,
        domain,
        result,
        observations: TaskObservations {
            compatibility,
            physical,
            inputs,
        },
    };
    validate_response(expected, &response)?;
    Ok(response)
}

/// Entry point of the native worker executable. No message bytes enter logs.
pub fn run_worker_stdio() -> Result<()> {
    run_worker(&mut io::stdin().lock(), &mut io::stdout().lock())
}

fn run_worker(reader: &mut impl Read, writer: &mut impl Write) -> Result<()> {
    write_handshake(writer)?;
    while let Some(response) = read_evaluate_request(reader)? {
        write_response(writer, &response)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn request() -> WorkerRequest {
        WorkerRequest {
            request: 19,
            round: 7,
            task: DeepBranchTask::new(
                2,
                AlgorithmId::Sha512,
                b"native IPC".to_vec(),
                DomainId::HistoryDeepBranchFrame,
            )
            .unwrap(),
            observations: ObservationRequest {
                counters: true,
                capture_budget: Some(20),
            },
        }
    }

    #[test]
    fn private_protocol_roundtrip_and_membership() {
        let request = request();
        let mut encoded = Vec::new();
        write_request(&mut encoded, &request).unwrap();
        let response = read_evaluate_request(&mut Cursor::new(encoded))
            .unwrap()
            .unwrap();
        validate_response(&request, &response).unwrap();
        let mut encoded = Vec::new();
        write_response(&mut encoded, &response).unwrap();
        let mut decoded = read_response(&mut Cursor::new(encoded), &request).unwrap();
        validate_response(&request, &decoded).unwrap();
        decoded.request += 1;
        assert!(validate_response(&request, &decoded).is_err());
        decoded.request -= 1;
        decoded.round += 1;
        assert!(validate_response(&request, &decoded).is_err());
        decoded.round -= 1;
        decoded.observations.inputs[0].data[10] ^= 1;
        assert!(validate_response(&request, &decoded).is_err());
    }

    #[test]
    fn packet_limits_truncation_trailing_and_build_mismatch() {
        assert!(read_packet(&mut Cursor::new(u32::MAX.to_be_bytes())).is_err());
        assert!(read_packet(&mut Cursor::new([0, 0])).is_err());
        assert!(read_packet(&mut Cursor::new([0, 0, 0, 1])).is_err());
        let mut encoded = Vec::new();
        write_handshake(&mut encoded).unwrap();
        read_handshake(&mut Cursor::new(&encoded)).unwrap();
        *encoded.last_mut().unwrap() ^= 1;
        assert!(read_handshake(&mut Cursor::new(&encoded)).is_err());
        let mut encoded = Vec::new();
        write_request(&mut encoded, &request()).unwrap();
        encoded.push(0);
        let length = (encoded.len() - 4) as u32;
        encoded[..4].copy_from_slice(&length.to_be_bytes());
        assert!(read_evaluate_request(&mut Cursor::new(encoded)).is_err());
    }

    #[test]
    fn stream_offsets_lengths_and_capture_descriptors_are_checked() {
        let mut packet = Encoder::new(4);
        packet.u64(1);
        packet.bytes(b"x").unwrap();
        let mut encoded = Vec::new();
        write_packet(&mut encoded, &packet.0).unwrap();
        assert!(read_chunks(&mut Cursor::new(encoded), 4, 1, |_| Ok(())).is_err());
        let mut packet = Encoder::new(4);
        packet.u64(0);
        packet.bytes(b"").unwrap();
        let mut encoded = Vec::new();
        write_packet(&mut encoded, &packet.0).unwrap();
        assert!(read_chunks(&mut Cursor::new(encoded), 4, 1, |_| Ok(())).is_err());
        let expected = request();
        let response =
            evaluate_request(&expected, &crate::rounds::control::CancellationToken::new());
        let mut packet = Encoder::new(3);
        packet.u64(response.request);
        packet.u64(response.round);
        packet.u16(response.position);
        packet.u16(response.algorithm.into());
        packet.u16(response.domain.into());
        packet.u8(0);
        packet
            .bytes(response.result.as_ref().unwrap().value())
            .unwrap();
        packet.counts(&response.observations.compatibility).unwrap();
        packet.counts(&response.observations.physical).unwrap();
        packet.u8(1);
        packet.u16(response.algorithm.into());
        packet.u64(u64::MAX);
        let mut encoded = Vec::new();
        write_packet(&mut encoded, &packet.0).unwrap();
        assert!(matches!(
            read_response(&mut Cursor::new(encoded), &expected),
            Err(Error::Decode(_))
        ));
    }
}
