from botocore.exceptions import ClientError


def _not_found(operation_name):
    return ClientError(
        {
            "Error": {"Code": "404", "Message": "Not Found"},
            "ResponseMetadata": {"HTTPStatusCode": 404},
        },
        operation_name,
    )


class _FakeS3Object:
    def __init__(self, store, bucket_name, key):
        self._store = store
        self.bucket_name = bucket_name
        self.key = key

    @property
    def _entry(self):
        return self._store.get((self.bucket_name, self.key))

    @property
    def content_length(self):
        if self._entry is None:
            raise _not_found("HeadObject")
        return len(self._entry[0])

    @property
    def content_encoding(self):
        if self._entry is None:
            raise _not_found("HeadObject")
        return self._entry[1].get("ContentEncoding")

    def load(self, **params):
        if self._entry is None:
            raise _not_found("HeadObject")

    def upload_fileobj(self, fileobj, ExtraArgs=None, Config=None):
        data = fileobj.read()
        self._store[(self.bucket_name, self.key)] = (data, dict(ExtraArgs or {}))

    def download_fileobj(self, fileobj, ExtraArgs=None, Config=None):
        if self._entry is None:
            raise _not_found("GetObject")
        fileobj.write(self._entry[0])

    def delete(self):
        self._store.pop((self.bucket_name, self.key), None)


class _FakeS3Client:
    def __init__(self, store):
        self._store = store

    def head_object(self, Bucket, Key, **params):
        if (Bucket, Key) not in self._store:
            raise _not_found("HeadObject")
        data, meta = self._store[(Bucket, Key)]
        return {"ContentLength": len(data), **meta}


class _FakeS3Bucket:
    def __init__(self, store, name):
        self._store = store
        self.name = name

    def Object(self, key):
        return _FakeS3Object(self._store, self.name, key)


class _FakeS3Resource:
    def __init__(self, store):
        self._store = store
        self.meta = type("Meta", (), {"client": _FakeS3Client(store)})()

    def Bucket(self, name):
        return _FakeS3Bucket(self._store, name)


class FakeS3Session:
    """In-memory boto3-compatible S3 session stub for tests."""

    def __init__(self, store):
        self._store = store

    def resource(self, service_name, **kwargs):
        assert service_name == "s3"
        return _FakeS3Resource(self._store)
