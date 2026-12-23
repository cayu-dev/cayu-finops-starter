# Look for another kind of waste

Use this when the company knows a waste the agent doesn't: stopped servers, old backups, test systems left on
overnight. The example adds stopped servers, whose disks are still paid for.

## Ask first

- What exactly is waste here, and what looks like it but isn't? The second becomes a test.
- What would someone do about it, and what could go wrong? That becomes the saving's `risk`.
- Does AWS already recommend on it? Then add its answer to the read. Don't invent a rule.

## Steps

1. **Read it** in `aws/collect.py`. The file runs alone in the sandbox, so it imports nothing of the project. Add a
   function, an empty list in `found`, and a call in the loop over regions. `attempt` turns a refusal into a gap.
   Read the ARN and the tags of **everything that acting on it would delete or change**, here the disks too. One of them may be tagged to be kept.

   ```python
   def stopped(ec2, region, account):
       paged = {"token_in": "NextToken", "token_out": "NextToken"}
       disks = {}
       for volume in pages(ec2.describe_volumes, "Volumes", **paged):
           for attached in volume["Attachments"]:
               disks.setdefault(attached["InstanceId"], []).append({
                   "resource": volume["VolumeId"], "arn": ec2_arn(region, account, "volume", volume["VolumeId"]), "region": region,
                   "tags": named(volume.get("Tags")), "type": volume["VolumeType"], "size_gb": volume["Size"],
               })  # fmt: skip
       return [
           {
               "resource": server["InstanceId"], "arn": ec2_arn(region, account, "instance", server["InstanceId"]), "region": region,
               "tags": named(server.get("Tags")), "disks": disks[server["InstanceId"]],
           }
           for group in pages(ec2.describe_instances, "Reservations", **paged)
           for server in group["Instances"]
           if server["State"]["Name"] == "stopped" and server["InstanceId"] in disks
       ]  # fmt: skip
   ```

   ```python
       found["stopped"] += attempt(f"stopped servers in {region}", lambda: stopped(ec2, region, account), [])
   ```

2. **Allow it.** Every call needs its action in `aws/read-only-policy.json`, and the same in `aws/role.json`. The two
   calls above are there already. Add only actions that read. A session's policy can't be longer than
   2,048 characters; a test checks that. After changing `aws/role.json`, the person deploys the stack again.
   A service that isn't used yet also needs its name in `REGIONAL` in `integrations/aws.py`. `tests/test_whole_read.py` runs the whole
   read on a stand-in and fails when a call has no permission or its service can't be reached.
   A kind of resource that isn't in `TAGGED` also needs a line in `tags_now`, which reads its tags again before an approved
   saving is sent. Without one they are unknown, and nothing is sent.
3. **Parse it** in `domain/account.py`: frozen dataclasses, a field in `Account`, and a line in `parse_account`.

   ```python
   @dataclass(frozen=True)
   class Disk:
       resource: Resource
       type: str
       size_gb: int


   @dataclass(frozen=True)
   class StoppedServer:
       resource: Resource
       disks: tuple[Disk, ...]
   ```

   ```python
           stopped=tuple(
               StoppedServer(
                   _resource(s, "EC2Instance"),
                   tuple(Disk(_resource(d, "EBSVolume"), d["type"], int(d["size_gb"])) for d in s["disks"]),
               )
               for s in data["stopped"]
           ),
   ```

4. **Judge and price it** in `domain/savings.py`, and add the function to `_find_all`. Take prices from the bill with
   `paid_rates`, not from a price list. It returns `None` when the bill has no such line, and the saving then says "not
   priced". The `id` must be the same every day, or people are asked again, and hold the ARN, because two regions may
   use one name. `resources` is what `domain/never_suggest.py` goes by: list everything the action touches, the one it is about
   first. One that is protected, or whose tags are `None`, keeps the whole saving out. So does a kind in `TAKES_OTHERS` there, until you read what it takes with it.

   ```python
   def _stopped(account: Account) -> list[Saving]:
       savings = []
       for server in account.stopped:
           it = server.resource
           rates = [(paid_rates(account, f"EBS:VolumeUsage.{disk.type}"), disk.size_gb) for disk in server.disks]
           priced = all(rate for rate, _ in rates)
           savings.append(
               Saving(
                   id=f"stopped:{it.arn}", resources=(it, *(disk.resource for disk in server.disks)),
                   kind=LEFTOVER,
                   title=f"Delete stopped EC2 server {it.name} and its disks",
                   low=sum(rate[0] * size for rate, size in rates) if priced else None,
                   high=sum(rate[1] * size for rate, size in rates) if priced else None,
                   basis="What this account pays per GB of disk",
                   evidence=(("Region", it.region), *((f"Disk {d.resource.name}", f"{d.size_gb} GB {d.type}") for d in server.disks)),
                   risk="Deleting it deletes its disks. Take a snapshot first, and ask its owner if it is started now and then.",
               )
           )  # fmt: skip
       return savings
   ```

   Two checks must not suggest the same resource twice: see how `_oversized` skips idle ones. Some usage names
   appear under more than one service (`TimedStorage-ByteHrs` is one), and `paid_rates` compares only the
   name. For those, compare `c.service` too.
5. **Make one up** in `sample/account.py`, so it is seen without an account:

   ```python
           "stopped": [
               {"resource": "i-sample-old-shop", "arn": _arn("instance/i-sample-old-shop"), "region": "us-east-1", "tags": {},
                "disks": [{"resource": "vol-sample-shop", "arn": _arn("volume/vol-sample-shop"), "region": "us-east-1", "tags": {},
                           "type": "gp3", "size_gb": 50}]},
           ],
   ```

   Add `"stopped"` to the empty lists in `an_account` (`tests/conftest.py`) too.
6. Add it to the README's sentence on what it finds, under "What it can and can't do".

**For S3**, two things differ. A bucket's name is part of the host unless the client is told otherwise, and the sandbox reaches only fixed hosts: use
`aws.client("s3", region_name=region, config=botocore.config.Config(s3={"addressing_style": "path"}))`, and one client for each bucket's region.
And permissions aren't named like the calls: [`list_buckets`](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListBuckets.html) needs `s3:ListAllMyBuckets`, and
[`get_bucket_lifecycle_configuration`](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetBucketLifecycleConfiguration.html) needs `s3:GetLifecycleConfiguration`. That
one answers a bucket without rules with the error `NoSuchLifecycleConfiguration`, which is an answer and not a gap. `tests/test_whole_read.py` compares names, so teach it these two.
A bucket's ARN is `arn:aws:s3:::NAME`, with no account in it, so let `tags_now` (`integrations/aws.py`) compare the account another way for it.

## Test without an account

In `tests/test_costs.py`, add the new kind to the list in `test_every_kind_of_waste_is_found_largest_first`. Test the amount, a disk type that isn't on the bill, and the case that only looks like waste. Test
that a saving is left out when only a disk is tagged to be kept, and when only a disk's tags are `None`. In `tests/test_aws_read.py`, give
the read a fake client, as `test_only_snapshots_that_nothing_uses_are_leftovers` does. Test that a running server
and one without disks are left out.

## Check with the real one

Reading AWS needs the person's yes. Compare what it finds with what the AWS console shows, and one amount with
the bill. Ask the owner of one finding whether it is really waste.
